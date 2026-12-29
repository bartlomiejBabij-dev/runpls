"""Everything runpls looks at. Each module covers one topic and exports a CHECK."""

from __future__ import annotations

from . import env, git, golang, java, node, php, python, ruby, rust, services, toolbox
from .common import Check

# The order decides which start command is suggested first. A project's own `make dev`
# beats anything we could infer, so the toolbox with Make, just and Task goes before
# the languages. Results are sorted by area later on, so there the order hardly matters.
CHECKS: tuple[Check, ...] = (
    *(check for check in toolbox.CHECKS if not check.is_stack),
    git.CHECK,
    node.CHECK,
    python.CHECK,
    golang.CHECK,
    rust.CHECK,
    ruby.CHECK,
    java.CHECK,
    php.CHECK,
    *(check for check in toolbox.CHECKS if check.is_stack),
    env.CHECK,
    services.CHECK,
    services.DATABASES_CHECK,
)
