"""Answer YAMM's own confirm/prompt dialogs (they replace ``window.confirm``/``prompt``)."""

from playwright.sync_api import Page, expect


def answer(page: Page, text: str | None = None, *, accept: bool = True) -> str:
    """Answer the open question (``text`` for a text question); return its message."""
    dialog = page.get_by_role("alertdialog")
    expect(dialog).to_be_visible()
    message = dialog.locator("p").inner_text()
    if text is not None:
        dialog.get_by_role("textbox").fill(text)
    if accept:
        dialog.locator("button[type=submit]").click()
    else:
        dialog.get_by_role("button", name="Abbrechen").click()
    expect(dialog).to_be_hidden()
    return message
