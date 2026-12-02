"""core/errors.py — Error domain yang diterjemahkan ke HTTP di main.py."""


class ConflictError(Exception):
    """Data bertabrakan dengan data lain (mis. unique constraint). Dibalas 409."""

    def __init__(self, detail: str = "Data bertentangan dengan data yang sudah ada.") -> None:
        super().__init__(detail)
        self.detail = detail
