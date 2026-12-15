import os
import tempfile

os.environ["FIXIT_RUNTIME"] = tempfile.mkdtemp()  # keep tests away from your real demo data
