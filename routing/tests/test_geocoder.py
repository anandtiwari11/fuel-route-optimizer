from unittest import mock

from django.test import SimpleTestCase

from routing.services.geocoder import GeocodingError, geocode


class GeocoderTests(SimpleTestCase):
    @mock.patch("routing.services.geocoder.requests.get")
    def test_gazetteer_hit_makes_no_external_call(self, get):
        result = geocode("Dallas, TX")
        self.assertEqual(result.source, "gazetteer")
        self.assertEqual(result.external_calls, 0)
        get.assert_not_called()

    @mock.patch("routing.services.geocoder.requests.get")
    def test_canadian_location_rejected_without_network(self, get):
        with self.assertRaises(GeocodingError):
            geocode("Toronto, ON")
        get.assert_not_called()

    @mock.patch("routing.services.geocoder.requests.get")
    def test_nominatim_result_outside_us_rejected(self, get):
        get.return_value = mock.Mock(
            status_code=200,
            json=lambda: [{"lat": "1", "lon": "2", "display_name": "X", "address": {"country_code": "ca"}}],
        )
        get.return_value.raise_for_status = lambda: None
        with self.assertRaises(GeocodingError):
            geocode("Some Obscure Place Xyz")
