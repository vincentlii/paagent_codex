"""Export a read-only Demo forward report; never calls a model or exchange."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pa_agent.operations.forward_report import main  # noqa: E402


if __name__ == '__main__':
    main()
