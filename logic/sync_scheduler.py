"""UI-independent periodic synchronization timer; no worker overlap."""
class SyncScheduler:
    def __init__(self, schedule, cancel, active, refresh, interval_ms=300000):
        self.schedule,self.cancel,self.active,self.refresh=schedule,cancel,active,refresh
        self.interval_ms=interval_ms
        self.timer=None
        self.running=False

    def start(self, immediate=False):
        if self.running:
            return
        self.running=True
        self.timer=self.schedule(1000 if immediate else self.interval_ms,self._tick)

    def _tick(self):
        self.timer=None
        if not self.running or not self.active():
            self.running=False
            return
        try:
            self.refresh()
        finally:
            if self.running and self.active():
                self.timer=self.schedule(self.interval_ms,self._tick)

    def stop(self):
        self.running=False
        if self.timer is not None:
            self.cancel(self.timer)
            self.timer=None
