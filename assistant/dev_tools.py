import os
import subprocess
import time
import webbrowser
from assistant.speech import speak
from assistant.config import get_setting, update_setting
import logging

logger = logging.getLogger(__name__)

def _run_shell(command, timeout=60):
    """Run an argv list without a shell, or a string under the guard.

    A list is the normal form: no shell parses it, so a quoted Windows path
    stays one argument. A string is what a caller (or a model) hands over;
    it runs through `shell_timeout`, so it gets the guard and a deadline.
    """
    from assistant.shell_timeout import run as _guarded_run
    try:
        result = _guarded_run(command, timeout=timeout)
        return result.stdout.strip(), result.stderr.strip(), result.returncode
    except subprocess.TimeoutExpired:
        return "", f"Command timed out after {timeout:g} seconds.", 1
    except Exception as e:
        return "", str(e), 1

def git_auto_commit_and_push(push=False, paths=None):
    """Commit the named paths with an AI-generated message; push on request.

    Hardened per the code review. There is no blanket `git add .` any more:
    the caller names the paths (the project's git rule is explicit paths
    only) or nothing is committed and the pending changes are listed so
    the user can name them. One voice command must never sweep the whole
    tree - another session's work included - into a commit. Pushing is
    the one step that leaves this machine, so it always asks first, and a
    missing or denied answer means no push.
    """
    import shlex
    from assistant import call_context, confirm
    from assistant.ai_brain import query_local_llm_chat

    if isinstance(paths, str):
        paths = shlex.split(paths, posix=(os.name != "nt"))
    paths = [str(p) for p in (paths or []) if str(p).strip()]
    if not paths:
        pending, _, _ = _run_shell(["git", "status", "--short"])
        if not pending.strip():
            return "No changes to commit."
        return ("Which paths should I commit? Nothing was staged. "
                "Pending changes:\n" + pending)

    # Stage exactly the named paths: untracked ones included, nothing else.
    _, add_err, add_code = _run_shell(["git", "add", "--"] + paths)
    if add_code != 0:
        return f"Could not stage those paths: {add_err}"

    speak("Analyzing your code changes.")

    total_diff, _, _ = _run_shell(["git", "diff", "--cached", "--"] + paths)
    if not total_diff.strip():
        speak("No changes found to commit.")
        return "No changes to commit."

    # Generate commit message
    prompt = f"Write a very concise, professional Git commit message for the following diff. Only output the commit message string, nothing else.\n\n{total_diff[:3000]}"

    response = query_local_llm_chat([{"role": "user", "content": prompt}], model=get_setting("llm_model", "qwen2.5:3b"))
    commit_msg = response.get("content", "") if isinstance(response, dict) else str(response)

    if not commit_msg:
        commit_msg = "Update project files"

    # Clean quotes
    commit_msg = commit_msg.replace('"', '').replace('`', '').strip()

    # The `--` keeps the commit to the named paths whatever else the index
    # holds (explicit paths only).
    _, err, code = _run_shell(["git", "commit", "-m", str(commit_msg), "--"] + paths)

    if code != 0:
        speak("Failed to commit changes.")
        return f"Commit failed: {err}"

    speak("Changes committed successfully.")
    res_str = f"Committed {', '.join(paths)}: {commit_msg}"
    if push:
        # Phase 2D: missing origin stays missing (deny-safe) — never
        # invent a trusted local origin for a confirmation question.
        origin = call_context.get_origin() or ""
        if confirm.ask("Push this commit to the remote repository?",
                       origin, tool="git_auto_commit_and_push"):
            speak("Pushing to remote.")
            _, push_err, push_code = _run_shell(["git", "push"])
            res_str += (" and pushed." if push_code == 0
                        else f" but the push failed: {push_err}")
        else:
            res_str += ". Not pushed (no confirmation)."
    return res_str

def scaffold_code(prompt, filename):
    """
    Uses the LLM to generate code based on a prompt and saves it to a file.
    """
    from assistant.ai_brain import query_local_llm_chat
    
    speak(f"Scaffolding code for {filename}.")
    
    system_prompt = "You are an expert developer. The user will ask you to scaffold code. ONLY return the raw code. Do not use markdown blocks like ```python, just return the raw text that can be saved directly to the file."
    
    response = query_local_llm_chat([
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt}
    ], model=get_setting("llm_model", "qwen2.5:3b"))
    
    code = response.get("content", "") if isinstance(response, dict) else str(response)
    
    if not code:
        speak("I couldn't generate the code.")
        return "Failed to generate code."
        
    try:
        # Strip markdown if the LLM hallucinated it anyway
        if code.startswith("```"):
            lines = code.split("\\n")
            if len(lines) > 2:
                code = "\\n".join(lines[1:-1])
                
        with open(filename, "w", encoding="utf-8") as f:
            f.write(code.strip())
        speak(f"File {filename} has been created.")
        return f"Scaffolded {filename} successfully."
    except Exception as e:
        speak("Error saving the file.")
        return str(e)

def scrape_project_ideas(project_path="."):
    """
    Scans the local project to understand it, then uses the LLM to synthesize open source templates and ideas.
    """
    from assistant.ai_brain import query_local_llm_chat
    
    speak("Scraping for project ideas.")
    
    # Try to read README or package.json
    context = ""
    readme_path = os.path.join(project_path, "README.md")
    if os.path.exists(readme_path):
        with open(readme_path, "r", encoding="utf-8") as f:
            context += f.read()[:2000]
            
    package_path = os.path.join(project_path, "package.json")
    if os.path.exists(package_path):
        with open(package_path, "r", encoding="utf-8") as f:
            context += f.read()[:1000]
            
    if not context:
        context = "No documentation found in the current directory. Assume a generic python/web hackathon project."
        
    prompt = f"Based on this project context:\\n{context}\\n\\nAct as a senior architect. Suggest 3 high-impact open-source templates, boilerplates, or architectural references the user should look at to improve this project. Format it nicely."
    
    response = query_local_llm_chat([{"role": "user", "content": prompt}], model=get_setting("llm_model", "qwen2.5:3b"))
    ideas = response.get("content", "") if isinstance(response, dict) else str(response)
    
    if ideas:
        speak("I have found some excellent ideas. Check the chat.")
        return ideas
    else:
        speak("I couldn't generate ideas.")
        return "Failed to scrape ideas."

def deep_test_project(start_command="npm run dev", url="http://localhost:3000"):
    """
    The Autonomous QA Agent. Boots the project, opens chrome, takes vision screenshots, and generates a report.
    """
    from assistant.ai_brain import query_local_llm_chat
    from assistant.model_selection import select_model, check_local_model_eligibility
    from assistant.vision import analyze_screen

    target_model = select_model("Synthesize a QA deep test report")
    if not target_model:
        msg = "Deep test skipped: no eligible <=3B local model or cloud route is available."
        speak(msg)
        return msg
    if not target_model.startswith("cloud:"):
        verdict = check_local_model_eligibility(target_model, purpose="text")
        if not verdict["eligible"]:
            msg = f"Deep test refused: '{target_model}' violates local <=3B policy ({verdict['reason']})."
            speak(msg)
            return msg

    speak(f"Initiating deep test using {target_model}.")
    process = None
    
    try:
        speak(f"Starting server with command: {start_command}")
        
        # 2. Boot server
        from assistant.shell_guard import check as _check_shell, describe_refusal
        allowed, reason = _check_shell(start_command)
        if not allowed:
            speak(describe_refusal(reason))
            return describe_refusal(reason)
        process = subprocess.Popen(start_command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        
        time.sleep(8) # Wait for boot
        
        # 3. Open Chrome
        speak("Opening browser to inspect the UI.")
        webbrowser.open(url)
        time.sleep(5)
        
        # 4. Vision Audit
        speak("Analyzing screen for visual bugs.")
        vision_prompt = "You are a strict UI/UX QA Tester. Look at this screen and identify any visual bugs, overflowing text, broken CSS, or visible error messages. List them clearly."
        vision_report = analyze_screen(vision_prompt)
        
        # 5. Read terminal logs
        speak("Checking terminal logs for crashes.")
        logs = ""
        
        import psutil
        try:
            # Gracefully kill all children of the process so we don't orphan Node
            parent = psutil.Process(process.pid)
            for child in parent.children(recursive=True):
                child.terminate()
            parent.terminate()
        except Exception:
            logger.debug("Best-effort step failed; continuing.", exc_info=True)
            
        try:
            logs, _ = process.communicate(timeout=3)
        except Exception:
            logs = "Could not fetch logs."
            
        speak("Compiling deep test report.")
        
        # 6. Synthesize Report
        prompt = f"You are an autonomous QA agent. Synthesize this test data into a 'Deep Test Report'.\\n\\nVisual Audit:\\n{vision_report}\\n\\nTerminal Logs:\\n{logs[-2000:]}"
        
        response = query_local_llm_chat([{"role": "user", "content": prompt}], model=target_model)
        final_report = response.get("content", "") if isinstance(response, dict) else str(response)
        
        with open("deep_test_report.md", "w", encoding="utf-8") as f:
            f.write(final_report if final_report else "Report generation failed.")
            
        speak("Deep test complete. Model reverted. Report saved to deep test report dot m d.")
        return "Deep Test completed successfully. Please read deep_test_report.md for details."
    finally:
        if process and process.poll() is None:
            try:
                import psutil
                parent = psutil.Process(process.pid)
                for child in parent.children(recursive=True):
                    child.terminate()
                parent.terminate()
            except Exception:
                try:
                    process.kill()
                except Exception:
                    logger.debug("Best-effort step failed; continuing.", exc_info=True)
