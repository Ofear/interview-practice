"""Short-lived local speech decoders, one per active recording."""
import json
import threading


class LiveWords:
    def __init__(self, new_decoder, limit):
        self.new_decoder = new_decoder
        self.limit = limit
        self.active = {}
        self.lock = threading.Lock()

    def discard(self, key):
        with self.lock:
            self.remove(key)

    def remove(self, key):
        record = self.active.pop(key, None)
        if record:
            record["expiry"].cancel()

    def read(self, key, number, pcm, end, check=None):
        with self.lock:
            record = self.active.get(key)
            if record is None:
                if number != 0 or len(self.active) >= 6:
                    raise ValueError("Unknown or busy recording")
                expiry = threading.Timer(110, self.discard, args=(key,))
                expiry.daemon = True
                record = {"decoder": self.new_decoder(), "size": 0, "next": 0, "words": [], "expiry": expiry}
                record["check"] = check
                record["audio"] = bytearray() if check else None
                self.active[key] = record
                expiry.start()
            if number != record["next"] or record["size"] + len(pcm) > self.limit:
                raise ValueError("Out-of-order or oversized recording")
            record["next"] += 1
            record["size"] += len(pcm)
            if record["audio"] is not None:
                record["audio"].extend(pcm)
            decoder = record["decoder"]
            try:
                accepted = pcm and decoder.AcceptWaveform(pcm)
                if accepted:
                    record["words"].append(json.loads(decoder.Result())["text"])
                if end:
                    record["words"].append(json.loads(decoder.FinalResult())["text"])
                    draft = " ".join(filter(None, record["words"]))
                else:
                    tail = "" if accepted else json.loads(decoder.PartialResult()).get("partial", "")
                    return " ".join(filter(None, [*record["words"], tail]))
            finally:
                if end:
                    self.remove(key)
        return record["check"](record["audio"], draft) if record["check"] else draft
