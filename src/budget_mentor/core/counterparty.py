import re


class CounterpartyExtractor:
    NOT_AVAILABLE = "Not available"
    _UPI = re.compile(r"^UPI\s*-\s*([^-]+)", re.IGNORECASE)
    _ACH = re.compile(r"^ACH\s+[CD]\s*-\s*([^-]+)", re.IGNORECASE)
    _NEFT = re.compile(r"^NEFT\s+(?:CR|DR|C|D)\s*-\s*[^-]+-([^-]+)", re.IGNORECASE)

    def extract(self, narration: str) -> str:
        normalized = re.sub(r"\s+", " ", narration).strip()
        for pattern in (self._UPI, self._ACH, self._NEFT):
            match = pattern.match(normalized)
            if match:
                return match.group(1).strip()
        if normalized.upper().startswith("NWD-"):
            return "ATM cash withdrawal"
        return self.NOT_AVAILABLE