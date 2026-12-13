"""KubeInspector: a secure, read-only-by-default Kubernetes diagnosis agent."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("kubeinspector")
except PackageNotFoundError:  # running from a source checkout without install
    __version__ = "2.0.0.dev0"
