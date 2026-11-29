from snippethub.ui.text import plain


def test_plain_escapes_markdown_controls_and_leaves_words_alone():
    assert plain("Hello World 42") == "Hello World 42"
    assert plain("[a](b)") == r"\[a\]\(b\)"
    assert plain("**x** _y_ `z` ![i](u) :smile: $m$") == r"\*\*x\*\* \_y\_ \`z\` \!\[i\]\(u\) \:smile\: \$m\$"
