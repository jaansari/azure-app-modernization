from flask import Flask, jsonify
from azure.identity import WorkloadIdentityCredential
from azure.keyvault.secrets import SecretClient
import os
import socket

app = Flask(__name__)


@app.route("/")
def home():
    return jsonify({
        "application": "Azure Application Modernization",
        "environment": os.getenv("APP_ENV", "local"),
        "hostname": socket.gethostname(),
        "version": "1.2.0"
    })


@app.route("/health")
def health():
    return jsonify({"status": "healthy"}), 200


@app.route("/keyvault")
def keyvault():
    try:
        vault_name = os.environ["KEY_VAULT_NAME"]
        vault_url = f"https://{vault_name}.vault.azure.net"

        credential = WorkloadIdentityCredential()

        client = SecretClient(
            vault_url=vault_url,
            credential=credential
        )

        secret = client.get_secret("app-config-secret")

        return jsonify({
            "keyvault": vault_name,
            "secret_retrieved": bool(secret.value),
            "authentication": "workload-identity"
        }), 200

    except Exception as exc:
        app.logger.error(
            "Key Vault access failed: %s",
            type(exc).__name__
        )

        return jsonify({
            "secret_retrieved": False,
            "status": "Key Vault access failed"
        }), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080)