import 'package:flutter_test/flutter_test.dart';
import 'package:lichterkette/api.dart';
import 'dart:io';

import 'package:lichterkette/devices.dart';
import 'package:lichterkette/key_store.dart';
import 'package:lichterkette/telemetry.dart';
import 'package:lichterkette/version.dart';

void main() {
  test('Schlüssel: Hex hin und zurück', () {
    final key = List<int>.generate(32, (i) => i * 7 % 256);
    expect(KeyStore.fromHex(KeyStore.toHex(key)), key);
    expect(KeyStore.fromHex('zz'), isNull);
  });

  test('Signatur identisch mit Firmware/lkctl (fester Testvektor)', () {
    final sig = LkClient.signature(List<int>.generate(32, (i) => i), 'POST', '/api/v1/state',
        '1700000000000', '{"on":true}'.codeUnits);
    expect(sig, 'cc318e935355febb99b4c10dabaa7605de3018f150612f4367d40272ab920881');
  });

  test('Zustand aus JSON (Format laut docs/api.md)', () {
    final s = LedState.fromJson({
      'on': true,
      'brightness': 40,
      'effect': {'type': 'breathe', 'period_ms': 4000, 'start': 1764950400000},
      'battery': {'mv': 2540, 'pct': 52, 'usb': false, 'charging': false, 'full': false, 'low': false},
    });
    expect(s.on, isTrue);
    expect(s.effect.type, 'breathe');
    expect(s.effect.periodMs, 4000);
    expect(s.battery.pct, 52);
  });

  test('Timer-JSON ohne Startzeit', () {
    final t = LkTimer(days: [1, 2], on: '17:00', off: '23:00', brightness: 60, effect: Effect('blink', periodMs: 1000, start: 5));
    final j = t.toJson();
    expect(j['days'], [1, 2]);
    expect((j['effect'] as Map).containsKey('start'), isFalse);
  });

  test('Dauer lesbar formatieren', () {
    expect(formatDuration(45), '45 min');
    expect(formatDuration(200), '3 h 20 min');
    expect(formatDuration(120), '2 h');
    expect(formatDuration(13 * 60 + 5), '13 h');
    expect(formatDuration(53 * 60), '2 Tage 5 h');
    expect(formatDuration(72 * 60), '3 Tage');
  });

  test('Akku: Schätzungen lesen und Laufzeit-Rechner', () {
    // Werte wie vom Emulator (2000 mAh, 60 %)
    final b = Battery.fromJson({
      'mv': 2560, 'pct': 60, 'usb': false, 'mah': 1200, 'capacity_mah': 2000, 'ma': -19,
      'runtime_min': 3737, 'runtime_max_min': 1079, 'runtime_off_min': 11869,
    });
    expect(b.chargeMin, isNull);
    expect(b.runtimeAt(100), 1079);
    expect(b.runtimeAt(0), 11869);
    final mid = b.runtimeAt(50)!;
    expect(mid, greaterThan(1079));
    expect(mid, lessThan(11869));
    // ältere Firmware ohne Schätzungen
    final old = Battery.fromJson({'mv': 2500, 'pct': 40});
    expect(old.mah, isNull);
    expect(old.runtimeAt(50), isNull);
  });

  test('App-Version passt zu pubspec.yaml', () {
    final m = RegExp(r'^version:\s*([0-9.]+)', multiLine: true).firstMatch(File('pubspec.yaml').readAsStringSync());
    expect(m?.group(1), appVersion);
  });

  test('Statistik: Ping enthält nur die erlaubten Felder', () {
    final devices = Devices(List<int>.filled(32, 0));
    final p = Telemetry.payload('0' * 32, devices);
    expect(p.keys.toSet(), {'id', 'app', 'platform', 'chains', 'fw'});
    expect(p['chains'], 0);
    expect(p['fw'], isEmpty);
    expect(p['app'], appVersion);
    // ohne --dart-define=TELEMETRY_URL ist die Statistik aus
    expect(Telemetry.available, isFalse);
  });
}
