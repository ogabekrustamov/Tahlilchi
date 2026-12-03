import os

# Unit tests never open a browser or reach soliq.uz.
os.environ.setdefault("FISCAL_CHECK", "off")
