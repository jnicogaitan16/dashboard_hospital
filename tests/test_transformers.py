from __future__ import annotations

from decimal import Decimal

from django.test import SimpleTestCase

from apps.etl.extractors import OcupacionRow
from apps.etl.transformers import (
    normalize_text,
    to_percentage,
    transform_ocupacion,
    validate_range,
    _split_servicio_subservicio,
)


class TransformersUnitTests(SimpleTestCase):
    def test_split_servicio_subservicio_c_prefijo(self):
        assert _split_servicio_subservicio("C-2.1.1.") == ("C-2", "C-2.1.1.")
        assert _split_servicio_subservicio("U-2.4.8.") == ("U-2", "U-2.4.8.")

    def test_normalize_text(self):
        assert normalize_text("  hola   mundo  ") == "hola mundo"

    def test_to_percentage_0_1(self):
        assert to_percentage(0.5) == Decimal("50.0")

    def test_to_percentage_0_100(self):
        assert to_percentage(86.54) == Decimal("86.54")

    def test_validate_range_ok(self):
        validate_range("x", Decimal("10"), Decimal("0"), Decimal("100"))

    def test_validate_range_raises(self):
        with self.assertRaises(ValueError):
            validate_range("x", Decimal("101"), Decimal("0"), Decimal("100"))

    def test_transform_ocupacion_calculates_pct_when_missing(self):
        rows = [
            OcupacionRow(
                codigo_subservicio="U-2.1.1.",
                nombre_subservicio="Urgencias",
                habilitado=10.0,
                en_operacion=10.0,
                ocupacion=5.0,
                porcentaje_ocupacion=None,
            )
        ]
        out = transform_ocupacion(rows)
        assert out[0].ocupacion_pct == Decimal("50.000")

    def test_transform_ocupacion_pct_from_fraction_like_aggregator(self):
        """Tras agregar varias líneas de detalle, el extractor entrega ocup/hab como fracción 0..1."""
        rows = [
            OcupacionRow(
                codigo_subservicio="U-3.1.4.",
                nombre_subservicio="Morgue",
                habilitado=2.0,
                en_operacion=1.0,
                ocupacion=1.0,
                porcentaje_ocupacion=0.5,
            )
        ]
        out = transform_ocupacion(rows)
        assert out[0].ocupacion_pct == Decimal("50.000")

    def test_transform_ocupacion_rejects_negative(self):
        rows = [
            OcupacionRow(
                codigo_subservicio="U-2.1.1.",
                nombre_subservicio="Urgencias",
                habilitado=-1.0,
                en_operacion=0.0,
                ocupacion=0.0,
                porcentaje_ocupacion=0.0,
            )
        ]
        with self.assertRaises(ValueError):
            transform_ocupacion(rows)

