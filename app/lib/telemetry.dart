// Anonyme Nutzungsstatistik (opt-in), siehe telemetry/README.md und docs/datenschutz.md.
//
// Nur aktiv, wenn die App mit --dart-define=TELEMETRY_URL=... gebaut wurde UND der Nutzer
// zugestimmt hat. Dann höchstens ein Ping pro Tag.
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import 'devices.dart';
import 'version.dart';

class Telemetry {
  static const url = String.fromEnvironment('TELEMETRY_URL');
  static bool get available => url.isNotEmpty;

  static const _storage = FlutterSecureStorage();
  static const _kConsent = 'telemetry_consent'; // 'yes' / 'no' / fehlt = noch nicht gefragt
  static const _kId = 'telemetry_id';
  static const _kLast = 'telemetry_last_day';

  /// null = noch nicht gefragt
  static Future<bool?> consent() async {
    final v = await _storage.read(key: _kConsent);
    return v == null ? null : v == 'yes';
  }

  static Future<void> setConsent(bool yes) async {
    await _storage.write(key: _kConsent, value: yes ? 'yes' : 'no');
    if (!yes) {
      // Neue ID beim nächsten Einschalten: alte Daten lassen sich nicht mehr zuordnen
      await _storage.delete(key: _kId);
      await _storage.delete(key: _kLast);
    }
  }

  static Future<String> _installId() async {
    final id = await _storage.read(key: _kId);
    if (id != null && RegExp(r'^[0-9a-f]{32}$').hasMatch(id)) {
      return id;
    }
    final rnd = Random.secure();
    final fresh = List.generate(16, (_) => rnd.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
    await _storage.write(key: _kId, value: fresh);
    return fresh;
  }

  /// Genau das, was gesendet wird (auch für die Anzeige „Was wird gesendet?“).
  static Map<String, dynamic> payload(String id, Devices devices) {
    final fw = devices.chains.values.map((c) => c.info?.fw).whereType<String>().toSet().toList()..sort();
    return {
      'id': id,
      'app': appVersion,
      'platform': Platform.isIOS ? 'ios' : 'android',
      'chains': devices.chains.length,
      'fw': fw,
    };
  }

  static Future<Map<String, dynamic>> preview(Devices devices) async =>
      payload(await _storage.read(key: _kId) ?? '<zufällige ID>', devices);

  static String _today() => DateTime.now().toUtc().toIso8601String().substring(0, 10);

  /// Einmal am Tag senden, wenn verfügbar und zugestimmt. Fehler werden ignoriert.
  static Future<void> maybePing(Devices devices) async {
    try {
      if (!available || await consent() != true) {
        return;
      }
      final today = _today();
      if (await _storage.read(key: _kLast) == today) {
        return;
      }
      final body = jsonEncode(payload(await _installId(), devices));
      final r = await http
          .post(Uri.parse('$url/v1/ping'), headers: {'content-type': 'application/json'}, body: body)
          .timeout(const Duration(seconds: 10));
      if (r.statusCode == 204 || r.statusCode == 200) {
        await _storage.write(key: _kLast, value: today);
      }
    } catch (_) {
      // offline o. Ä.: morgen wieder versuchen
    }
  }
}
