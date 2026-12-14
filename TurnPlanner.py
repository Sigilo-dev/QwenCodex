"""Bounded, chat-local working memory and sequential planning for complex turns."""
import re
from WorkQueue import Unit, WorkQueue, digest
from RepositoryFlow import database


def recall(history, prompt, limit):
    """Keep recent turns and a relevant older exchange without replaying tool grants."""
    terms = set(re.findall(r"[\w-]{4,}",prompt.casefold()))
    turns = []
    for message in history:
        if message["role"] == "user" or not turns:
            turns.append([])
        turns[-1].append(message)
    def score(i):
        words = set(re.findall(r"[\w-]{4,}",turns[i][0]["content"].casefold()))
        return len(terms & words), i
    if not turns:
        return []
    selected = {}
    for i in [len(turns)-1,*sorted(range(len(turns)-1),key=score,reverse=True)]:
        if limit < 100:
            break
        turn = turns[i]
        for m in (turn[:1]+turn[-1:] if len(turn)>1 else turn):
            text = m["content"]
            cap = min(limit,max(120,limit//2)) if len(text)>limit//2 else len(text)
            if not cap:
                continue
            if len(text)>cap:
                text = text[:cap//2-3]+" … "+text[-(cap//2):]
            selected.setdefault(i,[]).append(dict(role=m["role"],content=text))
            limit -= len(text)
    return [m for i in sorted(selected) for m in selected[i]]


def planning_notes(worker):
    """No filesystem or tool access for analysis roles. The executor owns all changes."""
    prompt = worker.prompt
    prefer = getattr(worker,"prefer_plan",False)
    if (not worker.task_store or worker.ledger or worker.after_clone or len(prompt)<(90 if prefer else 500)
            or worker.context_tokens<4096):
        return ""
    pieces = [p.strip() for p in re.split(
        r"(?im)\n+|(?<=[.!?;])\s+|\s+(?:y luego|después|then|además)\s+",prompt) if len(p.strip())>12]
    if len(pieces)<(1 if prefer else 3):
        return ""
    from OllamaClient import OllamaError
    schema = dict(type="object", properties={"message":dict(type="string",maxLength=350)},
                  required=["message"],additionalProperties=False)
    def analyze(block):
        if worker.isInterruptionRequested():
            raise InterruptedError("Cancelado.")
        msgs = [dict(role="system",content="Read only. Extract requested outcomes, constraints and checks in the user's language. Never claim completion or invent actions. No tools. JSON message, under 350 characters."),
                dict(role="user",content=block)]
        answer = worker.client.chat(msgs,worker.model,worker.context_tokens,schema=schema,direct=True)
        text = answer.get("message")
        if not isinstance(text,str) or not text.strip():
            raise ValueError("Invalid plan")
        return text.strip()[:350]
    count = min(3,1+len(prompt)//1500,len(pieces))
    blocks = ["\n".join(pieces[i*len(pieces)//count:(i+1)*len(pieces)//count])[:2800] for i in range(count)]
    tasks = [Unit(f"Requisitos {i+1}",digest(b),lambda _,b=b:analyze(b)) for i,b in enumerate(blocks)]
    def combine(parts):
        return "\n".join(dict.fromkeys(parts.values()))
    tasks.append(Unit("Organizando comprobaciones","1",combine,tuple(t.key for t in tasks)))
    try:
        with WorkQueue(database(worker.task_store),digest(["requirements-v1",worker.model,prompt]),
                       worker.isInterruptionRequested,worker.progress.emit) as queue:
            return queue.run(tasks)[tasks[-1].key]
    except (OllamaError,ValueError):
        if worker.isInterruptionRequested():
            raise InterruptedError("Cancelado.")
        worker.progress.emit("Continuando con las instrucciones originales…")
        return ""
