import os

# Unit tests never post traces over the network.
os.environ.setdefault("TRACE_SINK", "stdout")
