from typing import NamedTuple
from lark import Lark, Transformer
from lark.exceptions import LarkError
from archdots.core.exceptions import ParseException
from pathlib import Path

parser = Lark(r"""
        start: _NL? (item|function|_NL)+

        ?value: string
            | array | boolean | NUMBER

        item: NAME "=" value? (_NL|)

        NAME: /\w/+
        NUMBER: /-?\d+/

        !boolean: "true" | "false" | "True" | "False" 
        string: ESCAPED_STRING
        array: "(" (string | _NL)* ")"

        function: NAME "(" ")" "{" content "}" _NL?
        content: (TEXT | "{" content "}")*
        TEXT: /[^{}]+/

        _STRING_INNER: /.*?/
        _STRING_ESC_INNER: _STRING_INNER /(?<!\\)(\\\\)*?/

        ESCAPED_STRING : ("\"" _STRING_ESC_INNER "\"") | ("'" _STRING_ESC_INNER "'")

        %import common.NEWLINE -> _NL
        %import common.WS_INLINE
        %import common.SH_COMMENT
        %ignore WS_INLINE 
        %ignore SH_COMMENT
    """)


class QuotedStr(str):
    """String subclass preserving the original quote style from PKGBUILD."""

    quote: str

    def __new__(cls, value: str, quote: str = '"'):
        instance = super().__new__(cls, value)
        instance.quote = quote
        return instance


class Item(NamedTuple):
    key: str
    value: str


class Function(NamedTuple):
    name: str
    content: str


class PackageTransformer(Transformer):
    def function(self, items):
        name, content = items
        return Function(name, content[1:-1])

    def content(self, content):
        return "{" + "".join([str(token) for token in content]) + "}"

    def NAME(self, content):
        return str(content)

    def NUMBER(self, content):
        return str(content)

    def string(self, content):
        (s,) = content
        return QuotedStr(s[1:-1], quote=s[0])

    def boolean(self, content):
        (s,) = content
        return s.lower()

    def array(self, items):
        return items

    def item(self, key_value):
        k, v = key_value
        return Item(str(k), v)

    def start(self, items):
        return items


def parse_from_path(path: str | Path):
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()

    try:
        tree = parser.parse(text)
    except LarkError as e:
        raise ParseException(str(e), file=str(path))
    parsed_items: list[Function | Item] = PackageTransformer().transform(tree)

    items = [item for item in parsed_items if isinstance(item, Item)]
    funcs = [func for func in parsed_items if isinstance(func, Function)]

    return items, funcs

