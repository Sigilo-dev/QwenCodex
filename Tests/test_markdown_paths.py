from ChatWindow import MarkdownBrowser


def test_command_lines_keep_windows_destinations_intact():
    text = (
        "git clone https://github.com/example/repo "
        r"E:\Washer Repos\repo" "\n"
        "git config --global core.longpaths true\n"
    )
    assert MarkdownBrowser.make_markdown_paths_clickable(text) == text


def test_inline_windows_paths_remain_clickable_with_spaces():
    text = "Abre `E:\\Washer Repos\\src\\main.py`."
    result = MarkdownBrowser.make_markdown_paths_clickable(text)
    assert "qwenlocal://open?path=E%3A%5CWasher%20Repos%5Csrc%5Cmain.py" in result
    assert "[E:\\Washer Repos\\src\\main.py]" in result


def test_existing_markdown_links_are_not_rewritten():
    text = "[Repositorio](https://github.com/example/repo)"
    assert MarkdownBrowser.make_markdown_paths_clickable(text) == text
