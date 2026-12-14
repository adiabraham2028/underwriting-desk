from contextvars import ContextVar

current_document = ContextVar("current_document", default=None)
progress = {}


def describe(message):
    active = current_document.get()
    if active is not None:
        progress[active] = message
