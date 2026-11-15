"""One site for desktop, SDK, scientific methods, and contributors."""
from pathlib import Path
import ast
project='MechScape'
author='MechScape contributors'
root=Path(__file__).resolve().parents[1]
release=ast.literal_eval(ast.parse((root/'src/mechscape/_version.py').read_text()).body[1].value)
extensions=['myst_parser','sphinx.ext.autodoc','sphinx.ext.napoleon','sphinx.ext.doctest']
source_suffix={'.md':'markdown','.rst':'restructuredtext'}
html_theme='alabaster'
exclude_patterns=['_build','**/._*','._*']
autodoc_member_order='bysource'
myst_enable_extensions=['colon_fence']

def setup(app):
    from pygments.lexers.special import TextLexer
    app.add_lexer('mermaid',TextLexer)
