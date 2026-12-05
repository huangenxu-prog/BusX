"""Honor upstream HTTP backpressure across vehicle and arrival requests."""
import threading
import time
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError


class Backoff:
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        self.until=0
        self.lock=threading.Lock()

    def active(self):
        with self.lock:
            return self.clock()<self.until

    def observe(self,error):
        if not isinstance(error,HTTPError) or error.code not in (429,503):
            return
        value=(error.headers or {}).get("Retry-After","")
        if error.code==503 and not value:
            return
        try:
            delay=int(value)
        except (ValueError,TypeError):
            try:
                delay=parsedate_to_datetime(value).timestamp()-time.time()
            except (ValueError,TypeError,OverflowError):
                delay=10
        with self.lock:
            self.until=max(self.until,self.clock()+max(1,delay))
