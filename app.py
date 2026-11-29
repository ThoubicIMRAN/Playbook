"""Snippet Hub. Run with: streamlit run app.py"""

from pathlib import Path

import streamlit as st

from snippethub.config import ConfigError
from snippethub.context import get_context
from snippethub.ui import router

ENV_FILE = Path(__file__).resolve().with_name(".env")


def main() -> None:
    st.set_page_config(page_title="Snippet Hub", page_icon="📚", layout="wide")
    try:
        ctx = get_context(str(ENV_FILE))
    except ConfigError as exc:
        st.error(f"Configuration error: {exc}")
        st.stop()
    router.run(ctx)


if __name__ == "__main__":
    main()
