import re

DOCKER_IMAGE_COMMAND = re.compile(
    r"\b(?:docker|podman)[ \t]+(?:(?:container|image)[ \t]+)?(?:run|create|pull)\b([^\n;&|]*)"
)
WORD = re.compile(r"(?:\"(?:\\.|[^\"\\])*\"|'[^']*'|[^\s\"'])+")
FLAGS_WITHOUT_VALUE = {
    "--detach",
    "--init",
    "--interactive",
    "--no-healthcheck",
    "--privileged",
    "--publish-all",
    "--quiet",
    "--read-only",
    "--rm",
    "--tty",
}
SHORT_FLAGS_WITHOUT_VALUE = re.compile(r"-[ditPq]+")
PINNED_IMAGE = re.compile(r"[^\s@]+@sha256:[0-9a-f]{64}")
INTERPRETER = r"(?:sudo[ \t]+)?(?:\S*/)?(?:(?:ba|da|k|z)?sh|python[\d.]*|node|perl|ruby)\b"
DOWNLOAD = r"\b(?:curl|wget)\b"
DOWNLOAD_INTO_SHELL = re.compile(
    rf"{DOWNLOAD}[^\n;]*\|[ \t]*{INTERPRETER}"
    rf"|(?:{INTERPRETER}|\bsource\b|\beval\b|(?:^|[ \t;&|])\.)[^\n;|]*"
    rf"(?:<\(|\$\(|`)[ \t]*{DOWNLOAD}"
)


def unpinned_images(script: str) -> bool:
    return any(
        _names_unpinned_image(command[1]) for command in DOCKER_IMAGE_COMMAND.finditer(script)
    )


def runs_a_download(script: str) -> bool:
    return DOWNLOAD_INTO_SHELL.search(script) is not None


def _names_unpinned_image(arguments: str) -> bool:
    words = iter(WORD.findall(arguments))
    for word in words:
        if word in FLAGS_WITHOUT_VALUE or SHORT_FLAGS_WITHOUT_VALUE.fullmatch(word):
            continue
        if word.startswith("-"):
            if "=" not in word:
                next(words, None)
            continue
        image = word.strip("\"'")
        return not (image.startswith("$") or PINNED_IMAGE.fullmatch(image))
    return False
