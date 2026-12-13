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
