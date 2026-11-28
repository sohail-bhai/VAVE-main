import logging
logger = logging.getLogger(__name__)

import os
import time
import uuid
from pathlib import Path
from assistant.speech import speak

PROJECT_ROOT = Path(__file__).resolve().parent.parent

def get_data_dir() -> Path:
    override = os.environ.get("TEJAS_DATA_DIR")
    if override:
        return Path(override)
    from assistant.config import get_setting
    configured = get_setting("tejas_data_dir", "")
    if configured:
        return Path(configured)
    from assistant import paths
    return paths.data_root()

DATA_DIR = get_data_dir()

# Initialize ChromaDB Persistent Client
chroma_client = None
memory_collection = None
document_collection = None
_memory_enabled = False

def reset_chroma(data_dir=None):
    global chroma_client, memory_collection, document_collection, _memory_enabled, DATA_DIR
    if data_dir:
        DATA_DIR = Path(data_dir)
    else:
        DATA_DIR = get_data_dir()
    try:
        import chromadb
        chroma_client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma_db"))
        memory_collection = chroma_client.get_or_create_collection(
            name="tejas_memory",
            metadata={"hnsw:space": "cosine"}
        )
        document_collection = chroma_client.get_or_create_collection(
            name="tejas_documents",
            metadata={"hnsw:space": "cosine"}
        )
        _memory_enabled = True
    except Exception as e:
        logger.info(f"[TEJAS] WARNING: Could not initialize ChromaDB (Semantic Memory is disabled). Error: {e}")
        chroma_client = None
        memory_collection = None
        document_collection = None
        _memory_enabled = False

reset_chroma()

def remember_fact(fact, announce=True):
    """
    Saves a fact into TEJAS's permanent ChromaDB memory.

    ``announce=False`` is for a caller that has its own confirmation on
    screen (the Settings box), so the same save is not also read aloud.
    """
    if not _memory_enabled:
        return False
        
    try:
        # Generate a unique ID for this fact
        fact_id = str(uuid.uuid4())
        
        # Add to the vector database
        memory_collection.add(
            documents=[fact],
            ids=[fact_id],
            metadatas=[{"added": time.time()}],
        )
        if announce:
            speak("I have committed that to my permanent vector memory.")
        return True
    except Exception as e:
        logger.info(f"[Memory Error] Could not save to ChromaDB: {e}")
        return False

def list_memories(limit=200):
    """
    Returns stored facts as [{'id': ..., 'fact': ...}], newest store order.
    Empty list when semantic memory is unavailable.
    """
    if not _memory_enabled:
        return []

    try:
        data = memory_collection.get(limit=max(1, int(limit)))
    except Exception as e:
        logger.info(f"[Memory Error] Could not list memories: {e}")
        return []

    ids = data.get("ids") or []
    documents = data.get("documents") or []
    return [{"id": str(fact_id), "fact": str(fact)}
            for fact_id, fact in zip(ids, documents) if fact]


def forget_memory(fact_id):
    """Deletes one stored fact by id. Returns True when it was removed."""
    if not _memory_enabled or not fact_id:
        return False

    try:
        memory_collection.delete(ids=[str(fact_id)])
        return True
    except Exception as e:
        logger.info(f"[Memory Error] Could not delete memory: {e}")
        return False


def prune_memories(max_facts=None):
    """Remove duplicate and over-limit facts, keeping the newest copy.

    Nothing here reads like a chatbot transcript: a repeated fact is one fact,
    and an unbounded store slowly makes retrieval slower and vaguer. The cap
    comes from `memory_max_facts` (2000 by default, 0 means no cap).
    """
    if not _memory_enabled:
        return {"removed": 0, "kept": 0, "error": "memory is disabled"}
    try:
        from assistant.config import get_setting
        if max_facts is None:
            max_facts = int(get_setting("memory_max_facts", 2000) or 0)
    except (TypeError, ValueError):
        max_facts = 2000

    try:
        data = memory_collection.get(limit=100000)
    except Exception as error:
        logger.info(f"[Memory Error] Could not read memories for pruning: {error}")
        return {"removed": 0, "kept": 0, "error": str(error)}

    ids = [str(value) for value in (data.get("ids") or [])]
    documents = [str(value or "") for value in (data.get("documents") or [])]
    newest = {}
    order = []
    for fact_id, document in zip(ids, documents):
        key = " ".join(document.lower().split())
        if not key:
            continue
        if key in newest:
            newest[key] = fact_id
            continue
        newest[key] = fact_id
        order.append(key)

    kept_ids = [newest[key] for key in order]
    stale = kept_ids[:-max_facts] if max_facts and len(kept_ids) > max_facts else []
    duplicates = [fact_id for fact_id in ids if fact_id not in set(kept_ids)]
    remove = list(dict.fromkeys(duplicates + stale))
    if remove:
        try:
            memory_collection.delete(ids=remove)
        except Exception as error:
            logger.info(f"[Memory Error] Could not prune memories: {error}")
            return {"removed": 0, "kept": len(kept_ids), "error": str(error)}
    return {"removed": len(remove), "kept": len(kept_ids) - len(stale),
            "error": ""}


def get_relevant_memories_text(query, n_results=3):
    """
    Searches the vector database for the top n_results most relevant facts to the query.

    Distance-filtered: the collection is cosine space, where a match the
    model wrote down scores low and a sentence that merely shares a word
    scores high. Without the filter the turn prompt named three
    "memories" that were just the three nearest neighbours, relevant or
    not - junk the small model then answered from.
    """
    if not _memory_enabled:
        return ""

    try:
        if memory_collection.count() == 0:
            return "No permanent memories stored yet."

        results = memory_collection.query(
            query_texts=[query],
            n_results=min(n_results, memory_collection.count())
        )

        documents = results.get("documents", [[]])[0]
        distances = (results.get("distances") or [[]])[0]

        if not documents:
            return "No relevant permanent memories found."

        try:
            from assistant.config import get_setting
            max_distance = float(get_setting("memory_max_distance", 0.9))
        except Exception:
            max_distance = 0.9

        kept = [doc for doc, dist in zip(documents, distances)
                if dist is None or float(dist) <= max_distance]
        if not kept:
            return "No relevant permanent memories found."
        return "\n".join([f"- {doc}" for doc in kept])
    except Exception as e:
        logger.info(f"[Memory Error] Failed to query ChromaDB: {e}")
        return "Memory retrieval failed."


def recall_memories(query=""):
    """Readback: what TEJAS remembers, about everything or one topic.

    "What do you remember" and "what do you know about my sister" end
    here instead of at remember_fact, which would have recorded the
    question as a fact. Empty query lists the newest facts; a query does
    the same cosine search the turn prompt uses and reports what passed
    the distance bar - or says plainly that nothing matched.
    """
    if not _memory_enabled:
        return "Semantic memory is unavailable on this machine."
    query = str(query or "").strip()
    if query:
        found = get_relevant_memories_text(query, n_results=8)
        if found.startswith("- "):
            return "Here is what I remember about that:\n" + found
        return (f"I found nothing I remember about '{query}'. "
                "You can tell me with 'remember that ...'.")
    stored = list_memories(limit=10)
    if not stored:
        return "I have no permanent memories yet. Tell me things with 'remember that ...'."
    lines = "\n".join(f"- {m['fact']}" for m in stored)
    return f"Here is what I remember:\n{lines}"


def ingest_document(file_path):
    """Reads a PDF or text file, chunks it, and saves it to the document vector database."""
    if not _memory_enabled:
        return "Memory is disabled."
        
    try:
        if not os.path.exists(file_path):
            return f"File not found: {file_path}"
            
        text = ""
        if file_path.lower().endswith(".pdf"):
            import PyPDF2
            with open(file_path, "rb") as f:
                reader = PyPDF2.PdfReader(f)
                for page in reader.pages:
                    text += page.extract_text() + "\n"
        else:
            with open(file_path, "r", encoding="utf-8") as f:
                text = f.read()
                
        if not text.strip():
            return "Document is empty or could not be read."
            
        speak("Ingesting document. This might take a moment.")
        
        # Simple chunking strategy (e.g. 500 characters per chunk)
        chunk_size = 500
        chunks = [text[i:i+chunk_size] for i in range(0, len(text), chunk_size)]
        
        # We delete old document chunks for this file if we are re-ingesting
        # Note: A real app might want to keep track of sources. We will just use the file name as metadata.
        filename = os.path.basename(file_path)
        
        ids = [f"{filename}_chunk_{i}" for i in range(len(chunks))]
        metadatas = [{"source": filename} for _ in chunks]
        
        document_collection.add(
            documents=chunks,
            ids=ids,
            metadatas=metadatas
        )
        
        speak("Document ingested successfully.")
        return f"Ingested {len(chunks)} chunks from {filename}."
    except Exception as e:
        speak("Failed to ingest document.")
        return f"Error ingesting document: {e}"

def query_document(question, n_results=5):
    """Searches the document database for relevant chunks."""
    if not _memory_enabled:
        return "Memory is disabled."
        
    try:
        if document_collection.count() == 0:
            return "No documents ingested yet."
            
        results = document_collection.query(
            query_texts=[question],
            n_results=n_results
        )
        
        docs = results.get("documents", [[]])[0]
        if not docs:
            return "No relevant information found in documents."
            
        context = "\n...\n".join(docs)
        return context
    except Exception as e:
        return f"Error querying documents: {e}"


def main(argv=None):
    import sys
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--prune" in argv:
        result = prune_memories()
        if result["error"]:
            print(f"Prune failed: {result['error']}")
            return 1
        print(f"Removed {result['removed']} duplicate or over-limit fact(s); "
              f"{result['kept']} kept.")
        return 0
    print("Usage: python -m assistant.memory --prune")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
