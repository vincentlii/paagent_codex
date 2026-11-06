"""Print the complete frozen candidate definition. Does not touch a runtime home."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pa_agent.operations.forward_candidate import main  # noqa: E402


if __name__ == '__main__':
    main()
