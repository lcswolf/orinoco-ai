"""Standalone packaging metadata for the independently versioned signer service."""
from setuptools import setup

setup(
    name="orinoco-host-worker-signer",
    version="0.1.0",
    description="Isolated intermediate CA signer for Orinoco Host Worker",
    packages=["orinoco_host_worker_signer"],
    package_dir={"orinoco_host_worker_signer": "."},
    python_requires=">=3.12",
    install_requires=["cryptography>=51.0.1,<52"],
    entry_points={
        "console_scripts": [
            "orinoco-host-worker-signer=orinoco_host_worker_signer.__main__:main",
            "orinoco-host-worker-signer-backup=orinoco_host_worker_signer.backup:main",
        ]
    },
)
