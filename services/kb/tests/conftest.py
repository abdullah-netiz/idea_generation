import os

# Unit tests never post traces over the network and never download models.
os.environ.setdefault("TRACE_SINK", "stdout")
os.environ.setdefault("KB_SKIP_MODEL_LOAD", "1")
