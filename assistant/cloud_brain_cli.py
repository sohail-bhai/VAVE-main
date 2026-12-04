"""The terminal front of cloud_brain: set a key, test a provider, say where it stands.

Moved out of `cloud_brain` as-is. Every cloud_brain name it uses is reached
through that namespace at call time, so `mock.patch.object(cloud_brain,
set_key")` and friends still see the calls these commands make - and
`python -m assistant.cloud_brain` runs exactly what it ran before.
"""

from assistant import cloud_brain as _brain


def _cli_test(name=None, vision=False):
    """`--test` on its own walks the chain; `--test <provider>` checks one key."""
    if name:
        result = _brain.test_vision(name) if vision else _brain.test_provider(name)
        kind = "vision " if vision else ""
        if not result["ok"]:
            print(f"{result['provider']} {kind}check: FAILED - {result['detail']}")
            return 1
        print(f"{result['provider']} ({result['model']}) {kind}check: OK in "
              f"{result['seconds']}s - {result['detail']}")
        return 0
    reply = _brain.complete([{"role": "user", "content": _brain.CHECK_PROMPT}], tools=False)
    if not reply:
        print(f"no reply - {_brain.status()['detail']}")
        return 1
    print(f"{_brain.model_name()}: {str(reply.get('content', '')).strip()[:200]}")
    return 0


def _cli_set_key(args):
    """Store one provider's key from a terminal, optionally checking it.

    The key can be an argument or typed at a hidden prompt. An argument ends
    up in the shell's history, so the prompt is what this suggests.
    """
    known = [n for n in _brain.PRESETS if n != "custom"]
    remove = "--remove" in args
    verify = "--verify" in args or "--test" in args
    rest = [a for a in args if a not in ("--remove", "--verify", "--test")]
    if not rest:
        print("usage: python -m assistant.cloud_brain --set-key <provider> "
              "[key] [--verify] [--remove]")
        print("providers: " + ", ".join(known))
        return 2

    name = rest[0].strip().lower()
    if name not in known:
        print(f"unknown provider: {rest[0]}")
        print("providers: " + ", ".join(known))
        return 2
    label = _brain.PRESETS[name]["label"]

    if remove:
        _brain.set_key(name, "")
        print(f"removed the {label} key")
        return 0

    key = rest[1].strip() if len(rest) > 1 else ""
    if not key:
        import getpass
        try:
            key = getpass.getpass(f"{label} key (typing is hidden): ").strip()
        except (EOFError, KeyboardInterrupt):
            key = ""
    if not key:
        print("no key given; nothing saved")
        return 2

    other = _brain.duplicate_of(name, key)
    if other:
        print(f"that key is already saved for {_brain.PRESETS[other]['label']}; "
              f"one key per provider")
        return 1

    if not _brain.set_key(name, key):
        print(f"could not save the {label} key")
        return 1
    print(f"saved the {label} key ({len(key)} characters) in config.local.json")
    if verify:
        return _cli_test(name)
    print(f"check it with: python -m assistant.cloud_brain --test {name}")
    return 0


def main(argv=None):
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("--set-key", "-k"):
        return _cli_set_key(argv[1:])
    if "--test-vision" in argv:
        index = argv.index("--test-vision")
        after = argv[index + 1] if index + 1 < len(argv) else ""
        if after and not after.startswith("-"):
            # `--test-vision groq` checks one provider's vision model only.
            return _cli_test(after, vision=True)
        # The vision path is the one that had never made a real call. This is
        # the smallest honest exercise of it: a generated picture, a real
        # request, and the provider's answer or the reason there was none.
        try:
            picture = _brain._test_picture()
        except Exception as error:
            print(f"could not build a test picture: {error}")
            return 1
        answer = _brain.look(picture, "Describe this image in one short sentence.")
        if not answer:
            print(f"no answer - {_brain.status()['detail']}")
            print("Vision needs cloud_vision_enabled, a key, and a provider "
                  "whose preset has a vision_model.")
            return 1
        print(f"{_brain.model_name()}: {answer[:200]}")
        return 0
    wanted = None
    for index, item in enumerate(argv):
        if item == "--test":
            after = argv[index + 1] if index + 1 < len(argv) else ""
            if after and not after.startswith("-"):
                wanted = after
            break
        if item.startswith("--test="):
            wanted = item.split("=", 1)[1]
            break
    if wanted is not None or "--test" in argv:
        return _cli_test(wanted)
    print(_brain.describe())
    print("")
    state = _brain.status()
    print(f"_brain.status: {state['label']} - {state['detail']}")
    return 0


