from __future__ import annotations

"""
NOOD / PLACEHOLDER EDITOR

Deze file doet bewust:
- niets
- geen imports uit init.py
- geen services
- geen opslag
- geen side effects

Bestaat alleen zodat:
- init.py later editor.py kan importeren
- Home Assistant niet crasht
- ontwikkeling veilig kan doorgaan

Mag op elk moment worden vervangen.
"""


def async_setup_editor(*args, **kwargs) -> None:
    """
    Dummy entrypoint.

    Wordt bewust NIET gebruikt.
    """
    return None
