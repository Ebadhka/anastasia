import sys
sys.path.insert(0, '.')
from axiomc.lexer import tokenize

code = """module test

async func fetch_data(url: String) -> String
  effects: Pure
  requires: true
  ensures: true
{
    return "data"
}
"""
lex = tokenize(code)
for t in lex.tokens[:15]:
    print(t.kind, repr(t.text))
