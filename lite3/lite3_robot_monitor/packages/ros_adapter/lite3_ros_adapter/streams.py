"""Keep ROS native logs off the JSON event stream."""

import os
import sys
from lite3_ipc.framing import encode


class Events:
    def __init__(self):
        self.output = os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0)
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

    def send(self, event, **kw):
        self.output.write(encode(dict(event=event, **kw)))
