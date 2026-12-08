from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from bird_cards.config import ConfigurationError, load_config
from bird_cards.service import update_cards


def main() -> None:
    parser = argparse.ArgumentParser(description="Update 14-day bird photo-frame cards")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("/etc/bird-cards/site.toml"),
        help="site-specific TOML configuration",
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_config(args.config)
        cards = update_cards(config)
    except (ConfigurationError, RuntimeError, OSError, ValueError) as error:
        logging.getLogger("bird_cards").error("%s", error)
        sys.exit(1)
    logging.getLogger("bird_cards").info("Updated %d card(s) in %s", len(cards), config.output_dir)


if __name__ == "__main__":
    main()
