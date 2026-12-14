"""Local input and pre-tool hooks. Keep original chat text separate from execution."""
import re
from dataclasses import dataclass


# Correct only command words in instruction positions. Never spell-check payloads.
_COMMANDS = {
    "reemplaza": ("remplza", "remplaza", "reemplza", "reemplasa", "remplasa", "reemplaaz"),
    "reemplazar": ("remplazar", "remplzar", "reemplzar", "remplasar"),
    "cambia": ("camiba", "cambai", "canbia"),
    "cambiar": ("camibar", "canbiar", "cambair"),
    "actualiza": ("actuliza", "actualzia", "acutaliza", "actualisa"),
    "modifica": ("modifca", "modifcia", "modfica"),
    "corrige": ("corige", "corrije", "corrgie"),
    "edita": ("edtia", "eidta"),
    "clona": ("cloan", "colna", "clna"),
}
_FIX = {alias: word for word, aliases in _COMMANDS.items() for alias in aliases}
_ACTION = re.compile(r"(?i)\b(?:ree?mpl[aá]?z\w*|sustitu\w*|edit\w*|modific\w*|actualiz\w*|"
                     r"cambi\w*|corrig\w*|arregl\w*|replace|change|update|modify|fix)\b")
_POSITION = re.compile(r"(?i)(?:^|[,:;.!]\s*|\b(?:y|luego|después|despues|favor|puedes|debes|"
                       r"quiero que|tienes que|necesito que|repositorio|repo|modelo|proyecto|please|then|and)\s+)$")
_TOKEN = re.compile(
    r'(?is)(?P<protected>\x60\x60\x60.*?(?:\x60\x60\x60|$)|\x60[^\x60]*\x60|"[^"]*"|'
    r"'[^'\n]+'|“[^”]*”|https?://\S+|[a-z]:[\\/][^\n]*|(?:\S*[\\/])\S+|\w+\.\w+)"
    r"|(?P<word>\b[a-záéíóúñ]+\b)")
_LITERAL = re.compile(r"(?i)\b(?:contenido(?: literal)?|texto exacto|literalmente|con el texto|"
                      r"with content|verbatim|literal text)\s*[:=]?")


@dataclass(frozen=True)
class TaskInput:
    text: str
    editing: bool
    local_only: bool
    list_files: bool

    def guidance(self):
        hints = []
        if self.editing:
            hints.append("An edit needs actual file changes. Inspect source as needed. "
                         "Checking or creating a directory is not an edit. If blocked, name the missing evidence.")
        if self.local_only:
            hints.append("Keep changes local. Do not commit or push.")
        if self.list_files:
            hints.append("Report file paths from verified changes.")
        return "\n".join(hints)


def process_input(text):
    literal = _LITERAL.search(text)
    head = text[:literal.start()] if literal else text
    words = []
    def transform(match):
        if match["protected"]:
            return match[0]
        token = match[0]
        key = token.casefold()
        prefix = head[max(0, match.start()-40):match.start()].lstrip()
        if key in _FIX and _POSITION.search(prefix) and not prefix.rstrip().endswith(("=", ".", "/")):
            if _FIX[key] != "clona" or "github.com/" in head.lower():
                token = _FIX[key]
        words.append(token.casefold())
        return token
    normalized = _TOKEN.sub(transform, head) + text[len(head):]
    prose = " ".join(words)
    editing = bool(_ACTION.search(prose) and not re.search(r"\b(?:crea\w*|mkdir|make)\b", prose))
    return TaskInput(normalized, editing,
                     bool(re.search(r"\b(?:no|sin|ni|without|never|not)\b.{0,45}\b(?:commit|push)\b", prose)),
                     bool(re.search(r"\b(?:dime|lista|indica|muestra|list|report)\b.{0,45}\b(?:archivos|rutas|files|paths)\b", prose)))


# Routes are chosen from the user's prose, never from model-generated operations.
_DRAFT = re.compile(
    r"\b(?:pr[oó]mpts?|promt|plantilla|template|instrucciones|gu[ií]a|tutorial|"
    r"ejemplo de|sample|example of|pseudoc[oó]digo)\b", re.I)
_WRITING = re.compile(
    r"\b(?:cre[ae]\w*|escrib\w*|redact\w*|genera\w*|prepara\w*|dame|haz\w*|"
    r"quiero|necesito|mejora\w*|corrige\w*|tradu\w*|reformul\w*|diseñ\w*|"
    r"write|draft|give me|create|make|generate|improve|rewrite|translate)\b", re.I)
_NO_ACTION = re.compile(
    r"\b(?:(?:nada de|sin|nunca|no(?: quiero que)?|never|do not|don't|without)\s+"
    r"(?:(?:lo|me|vayas a|intentes|volver a|el|realmente|actually)\s+)*"
    r"(?:clon\w*|ejecut\w* (?:nada|comandos|git)|uses? herramientas|execute|run|use tools|"
    r"(?:analiz\w*|busc\w*|consult\w*|acced\w*|toqu\w*|revis\w*|access|check|search|"
    r"us\w*|abr\w*|conect\w*|visit\w*|inspect\w*|busqu\w*|entres|mires|open)"
    r".{0,35}\b(?:github|git|repositorio|repo|repository))|"
    r"(?:ejemplo|example|comando|command)(?=\s*[:：])|(?:s[oó]lo|es|just|only)\s+(?:un |an? )?(?:ejemplo|example|texto|text)|"
    r"no (?:es )?un repositorio real)\b", re.I)
_CLONE_ORDER = re.compile(
    r"(?:^|[.!?;,:]\s*|\b(?:y|luego|despu[eé]s|ahora|primero|por favor|please|then|and)\s+)"
    r"\s*[¿¡]?(?:[-*] |(?:paso |step )?\d+[.):-]\s*)?"
    r"(?:(?:quiero que|necesito que|te pido que|tienes que|puedes|podr[ií]as|"
    r"quiero|necesito|favor de|can you|could you|please|go ahead and|execute|ejecuta|haz un)\s+)*"
    r"(?:me\s+)?(?:git\s+)?(?:cl[oó]na(?:r|me|los|las|lo|la)?|clones?|clonemos)\b", re.I | re.M)
_CLONE_WORD = re.compile(r"\b(?:git\s+clone|cl[oó]n(?:a(?:r|me|los|las|lo|la|ndo)?|e[s]?|ing))\b", re.I)


def request_route(prompt, history=()):
    """Only an affirmative instruction in the current turn can trigger Git."""
    text = process_input(prompt).text
    # Keep quoted content for inference but exclude it from operation detection.
    prose = _TOKEN.sub(lambda m: " " if m["protected"] else m[0], text).strip()
    # A later documentation step ("instrucciones de instalación") is not
    # a request to draft the task. Keep explicit writing and no-action guards.
    order = _CLONE_ORDER.search(prose)
    subject = _DRAFT.search(prose)
    if (order and subject and order.start() < subject.start()
            and subject[0].casefold() == "instrucciones"
            and re.match(r"(?i)\s+de\s+(?:instalaci[oó]n|uso|compilaci[oó]n)\b", prose[subject.end():])):
        subject = _DRAFT.search(prose, subject.end())
    git_reference = re.search(r"\b(?:github|git|repository|repositorio|repo)\b", text, re.I)
    if (_NO_ACTION.search(prose) or
            (subject and (subject.start() == 0 or _WRITING.search(prose[:subject.start()])))):
        return "text"
    if re.match(r"(?i)^[¿\s]*(?:explica\w*|c[oó]mo|qu[eé]|why|how|explain|what|"
                r"traduce|translate|resume|summarize|simula|imagina)\b", prose):
        if _CLONE_WORD.search(text) or re.search(r"(?i)\bgithub\b", text):
            return "text"
    if _CLONE_ORDER.search(prose):
        return "clone"
    if _CLONE_WORD.search(prose):
        return "text"
    if _CLONE_WORD.search(text) and not re.search(
            r"(?i)\b(?:archivo|file|contenido|guarda|save|edit\w*)\b", prose):
        return "text"
    if git_reference and re.fullmatch(r"(?i)(?:github|link|url|repo(?:sitorio)?|repository|[\s:.-])*", prose):
        return "text"
    previous = next((m["content"] for m in reversed(history) if m.get("role") == "user"), "")
    if _DRAFT.search(previous) and re.match(
            r"(?i)^(?:hazlo (?:m[aá]s|en)|mej[oó]ralo|reform[uú]lalo|a[nñ]ade al prompt|"
            r"make it|rewrite it|m[aá]s (?:corto|largo|claro))\b", prose):
        return "text"
    return "project"


def draft_fields(prompt):
    """Keep user-supplied form fields available even if the model drops them."""
    if not re.search(r"(?i)\b(?:pr[oó]mpts?|promt|plantilla|template)\b", prompt):
        return []
    lines = prompt.splitlines()
    fields = []
    for line in lines[1:]:
        match = re.fullmatch(r"\s*([\w][\w /()áéíóúñ-]{1,55}):\s*", line)
        if match and not re.search(r"(?i)\b(?:ejemplo|siguiente|plantilla|template|como|prompt|example)\b", match[1]):
            fields.append(match[1].strip())
    return list(dict.fromkeys(fields)) if len(fields) >= 2 else []


def complete_draft(answer, fields):
    missing = [field for field in fields if field.casefold() not in answer.casefold()]
    if missing:
        answer += "\n\n" + "\n".join(f"- **{field}:** […]" for field in missing)
    return answer
