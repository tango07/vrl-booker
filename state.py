import threading

_resume = threading.Event()


def wait_resume(cancelled, timeout=300):
    _resume.clear()
    waited = 0
    while waited < timeout and not cancelled() and not _resume.wait(1):
        waited += 1


def resume():
    _resume.set()

