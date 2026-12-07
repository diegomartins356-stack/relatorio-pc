#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Entrypoint de compatibilidade do Ponte PC.

Mantém `iniciar.bat`, `iniciar-oculto.vbs` e os atalhos antigos do Windows
funcionando; todo o código vive no pacote `ponte_pc`.
"""
from ponte_pc.cli import main

if __name__ == "__main__":
    raise SystemExit(main())