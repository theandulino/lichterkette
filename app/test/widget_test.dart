import 'package:flutter_test/flutter_test.dart';
import 'package:lichterkette/api.dart';
import 'package:lichterkette/key_store.dart';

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
}
