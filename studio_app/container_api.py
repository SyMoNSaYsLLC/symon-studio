from runtime.container_model import proof
from runtime.health import ProbeError
from .api import create_app
from .server import serve


class Model:
    """The model supervisor reports live evidence only while its own GPU child exists."""
    def poll(self):
        try:
            return None if proof()["completion_verified"] else 1
        except (ProbeError, KeyError):
            return 1


if __name__ == "__main__":
    serve(create_app(Model(), proof()))
