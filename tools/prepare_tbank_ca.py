"""Набор сертификатов только для приложения"""

import hashlib
import ssl
from pathlib import Path

import certifi
import requests


def main():
    text = Path(certifi.where()).read_text(encoding="ascii")
    for name in ["russian_trusted_root_ca_pem.crt", "russian_trusted_sub_ca_pem.crt"]:
        response = requests.get("https://gu-st.ru/content/lending/" + name, timeout=30)
        response.raise_for_status()
        certificate = response.content.decode("ascii")
        der = ssl.PEM_cert_to_DER_cert(certificate)
        print(name, "SHA256", hashlib.sha256(der).hexdigest())
        text += "\n" + certificate
    output = Path(__file__).resolve().parents[1] / "research_runs/tbank-ca-bundle.pem"
    output.parent.mkdir(exist_ok=True)
    output.write_text(text, encoding="ascii")
    ssl.create_default_context(cafile=str(output))
    print("Набор сертификатов приложения:", output)


if __name__ == "__main__":
    main()
