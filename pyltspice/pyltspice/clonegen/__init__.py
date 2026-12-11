"""Behavioural clones of LTspice's encrypted Analog Devices models.

The encrypted models only run inside LTspice. This package characterises each one as a black
box (test benches run by the user's own LTspice under Wine, `ltspice.py`), fits a TuxSpice
behavioural template per part family to the measurements, and writes the result to
`config.CLONE_DIR` in the user's data dir. Like the extracted library, clones are generated
locally from the user's LTspice install and never committed or redistributed.
"""
