import 'package:material_ui/material_ui.dart';

import 'api.dart';

/// Akkustand als Symbol + Prozent (+ Blitz beim Laden).
class BatteryChip extends StatelessWidget {
  const BatteryChip(this.battery, {super.key});
  final Battery? battery;

  @override
  Widget build(BuildContext context) {
    final b = battery;
    if (b == null) {
      return const SizedBox.shrink();
    }
    final IconData icon;
    if (b.charging) {
      icon = Icons.battery_charging_full;
    } else if (b.pct >= 90) {
      icon = Icons.battery_full;
    } else if (b.pct >= 60) {
      icon = Icons.battery_5_bar;
    } else if (b.pct >= 35) {
      icon = Icons.battery_3_bar;
    } else if (b.pct >= 15) {
      icon = Icons.battery_2_bar;
    } else {
      icon = Icons.battery_alert;
    }
    final color = b.low ? Theme.of(context).colorScheme.error : null;
    return Row(mainAxisSize: MainAxisSize.min, children: [
      Icon(icon, size: 18, color: color),
      const SizedBox(width: 2),
      Text('${b.pct} %', style: TextStyle(color: color)),
    ]);
  }
}

String errorText(Object e) {
  if (e is LkApiException) {
    switch (e.code) {
      case 'unauthorized':
        return 'Nicht gekoppelt oder falscher Schlüssel';
      case 'pairing_closed':
        return 'Kopplung nicht offen: Taster an der Kette 3× kurz drücken';
      case 'unsupported_effect':
        return 'Effekt nur bei antiparallelen Ketten';
    }
    return e.message.isEmpty ? e.code : e.message;
  }
  return 'Kette nicht erreichbar';
}

void showError(BuildContext context, Object e) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(errorText(e))));
}
