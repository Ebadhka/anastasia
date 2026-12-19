"""
CAIR — Contract-Aware IR prototip.

Пайплайн:
    natural_language / template  ->  SGG (граф)  ->  CV (верификация)
                                                     ->  CC (код: Python/MLIR)

MVP: rule-based генераторы графов (без LLM), чтобы проверить архитектуру.
"""
__version__ = "0.1.0"