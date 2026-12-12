"""Tiny Streamlit app with one .st-emotion-cache-* rule, for trying st-emotion-css.

The hash below was read from the live DOM on Streamlit 1.68.0. On another
Streamlit version it may differ: that is what snapshot/fix repairs.
"""

import streamlit as st

st.html(
    """<style>
/* Primary button text: bold and uppercase */
.st-key-go .st-emotion-cache-15w91sy {
    --app-css: "app Primary button text .15w91sy @ .st-key-go";
    text-transform: uppercase;
    font-weight: 700;
}
</style>"""
)

st.title("st-emotion-css minimal example")
st.write("One emotion-cache rule styles the button below.")
st.button("Go", key="go")

if st.toggle("Show details", key="details"):
    st.info("This element only appears in the 'details' state.")
