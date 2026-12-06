"""Build only explicitly reviewed content. Historical raw import lives in Git."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from content.quotes.curate import main

if __name__ == '__main__':
    main()
