"""Modele danych publicznego API."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


UINT32_MAX = 2**32 - 1
Uint32 = Annotated[int, Field(strict=True, ge=0, le=UINT32_MAX)]


class RsaPublicKey(BaseModel):
    """Edukacyjny klucz publiczny RSA."""

    model_config = ConfigDict(extra="forbid")

    n: Uint32 = Field(
        description="Moduł RSA; biblioteka C wymaga wartości co najmniej 2."
    )
    e: Uint32 = Field(
        description="Wykładnik publiczny; biblioteka C wymaga wartości dodatniej."
    )


class RsaEncryptRequest(BaseModel):
    """Dane wejściowe demonstracyjnego szyfrowania RSA."""

    model_config = ConfigDict(extra="forbid")

    message: Uint32 = Field(
        description="Liczba do zaszyfrowania; musi być mniejsza od n."
    )
    public_exponent: Uint32
    modulus: Uint32


class RsaEncryptResponse(BaseModel):
    """Wynik demonstracyjnego szyfrowania RSA."""

    ciphertext: Uint32


class RsaDecryptRequest(BaseModel):
    """Dane wejściowe demonstracyjnego deszyfrowania RSA."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{
            "ciphertext": 2790, "private_exponent": 2753, "modulus": 3233,
        }]},
    )

    ciphertext: Uint32
    private_exponent: Uint32 = Field(
        description="Wykładnik prywatny; biblioteka C wymaga wartości dodatniej."
    )
    modulus: Uint32


class RsaDecryptResponse(BaseModel):
    """Odzyskana wiadomość liczbowa."""

    message: Uint32


class RsaTextEncryptRequest(BaseModel):
    """Tekst UTF-8 i publiczna część edukacyjnego klucza RSA."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{
            "text": "HELLO", "public_exponent": 17, "modulus": 3233,
        }]},
    )

    text: str = Field(strict=True, description="Od 1 do 128 bajtów UTF-8.")
    public_exponent: Uint32
    modulus: Uint32


class RsaTextEncryptResponse(BaseModel):
    """Każdy element jest szyfrogramem jednego bajtu UTF-8."""

    ciphertexts: list[Uint32]


class RsaTextDecryptRequest(BaseModel):
    """Szyfrogramy bajtów UTF-8 i prywatna część klucza RSA."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{
            "ciphertexts": [3000, 28, 2726, 2726, 1307],
            "private_exponent": 2753,
            "modulus": 3233,
        }]},
    )

    ciphertexts: list[Uint32] = Field(
        min_length=1,
        max_length=128,
        description="Od 1 do 128 szyfrogramów, po jednym na bajt UTF-8.",
    )
    private_exponent: Uint32 = Field(
        description="Wykładnik prywatny; biblioteka C wymaga wartości dodatniej."
    )
    modulus: Uint32


class RsaTextDecryptResponse(BaseModel):
    """Tekst odtworzony po deszyfrowaniu i walidacji UTF-8."""

    text: str


class RsaKeygenRequest(BaseModel):
    """Parametry generowania edukacyjnych kluczy RSA."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [{"p": 61, "q": 53, "e": 17}]},
    )

    p: Uint32 = Field(description="Pierwsza liczba pierwsza.")
    q: Uint32 = Field(description="Druga liczba pierwsza, różna od p.")
    e: Uint32 = Field(description="Wykładnik publiczny, względnie pierwszy z phi.")


class RsaKeygenResponse(BaseModel):
    """Parametry edukacyjnej pary kluczy obliczone przez CryptoCore."""

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"n": 3233, "e": 17, "d": 2753, "phi": 3120}
    ]})

    n: Uint32 = Field(description="Moduł RSA, iloczyn p i q.")
    e: Uint32 = Field(description="Wykładnik publiczny.")
    d: Uint32 = Field(description="Prywatny wykładnik, ujawniany w demonstracji.")
    phi: Uint32 = Field(description="Wartość funkcji Eulera (p - 1) * (q - 1).")


class RsaParametersResponse(BaseModel):
    """Publiczne dane wejściowe gotowe do istniejącego RSA keygen."""

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"p": 61_261, "q": 55_799, "e": 65_537}
    ]})

    p: Uint32 = Field(description="16-bitowa liczba pierwsza.")
    q: Uint32 = Field(description="Inna 16-bitowa liczba pierwsza.")
    e: Uint32 = Field(description="1 < e < phi oraz NWD(e, phi) = 1.")


class ErrorDetail(BaseModel):
    """Stabilny kod błędu i komunikat dla użytkownika."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Wspólny format kontrolowanych błędów API."""

    error: ErrorDetail


class DhExchangeRequest(BaseModel):
    """Parametry edukacyjnej wymiany DH; walidację matematyczną wykonuje C."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={"examples": [
            {"prime": 23, "generator": 5, "alice_secret": 6, "bob_secret": 15}
        ]},
    )

    prime: Uint32 = Field(description="Liczba pierwsza p; sprawdzana przez CryptoCore.")
    generator: Uint32 = Field(description="2 <= g < p; pierwotność nie jest sprawdzana.")
    alice_secret: Uint32 = Field(description="Dodatni sekret Alice; może być >= p.")
    bob_secret: Uint32 = Field(description="Dodatni sekret Boba; może być >= p.")


class DhExchangeResponse(BaseModel):
    """Wartości publiczne i sekrety obliczone niezależnie dla obu stron w C."""

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"alice_public": 8, "bob_public": 19, "alice_shared_key": 2, "bob_shared_key": 2}
    ]})

    alice_public: Uint32 = Field(description="A = g^a mod p")
    bob_public: Uint32 = Field(description="B = g^b mod p")
    alice_shared_key: Uint32 = Field(description="K_A = B^a mod p")
    bob_shared_key: Uint32 = Field(description="K_B = A^b mod p")


class DhParametersResponse(BaseModel):
    """Publiczne parametry gotowe do istniejącej wymiany DH."""

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"prime": 65_521, "generator": 17}
    ]})

    prime: Uint32 = Field(description="16-bitowa liczba pierwsza p.")
    generator: Uint32 = Field(description="Generator grupy o pełnym rzędzie p - 1.")
