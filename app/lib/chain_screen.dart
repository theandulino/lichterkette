import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'api.dart';
import 'devices.dart';
import 'widgets.dart';

/// Detailansicht einer Kette: Effekte, Timer, Einstellungen, Status.
class ChainScreen extends StatefulWidget {
  const ChainScreen({super.key, required this.chain});
  final Chain chain;

  @override
  State<ChainScreen> createState() => _ChainScreenState();
}

class _ChainScreenState extends State<ChainScreen> {
  List<LkTimer>? _timers;
  double _period = 4000;

  Chain get chain => widget.chain;

  @override
  void initState() {
    super.initState();
    _period = (chain.state?.effect.periodMs ?? 4000).toDouble().clamp(500, 10000);
    _loadTimers();
  }

  Future<void> _loadTimers() async {
    try {
      final t = await chain.client.timers();
      if (mounted) {
        setState(() => _timers = t);
      }
    } catch (_) {}
  }

  Future<void> _run(Future<void> Function() f, [String? ok]) async {
    try {
      await f();
      if (ok != null && mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(ok)));
      }
    } catch (e) {
      if (mounted) {
        showError(context, e);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: chain,
      builder: (context, _) {
        final s = chain.state;
        final info = chain.info;
        return Scaffold(
          appBar: AppBar(title: Text(chain.name.isEmpty ? chain.id : chain.name)),
          body: RefreshIndicator(
            onRefresh: () async {
              await chain.refresh();
              await _loadTimers();
            },
            child: ListView(padding: const EdgeInsets.all(16), children: [
              if (chain.error != null)
                Card(
                  color: Theme.of(context).colorScheme.errorContainer,
                  child: ListTile(title: Text(chain.error!)),
                ),
              // --- Licht
              if (s != null) ...[
                SwitchListTile(
                  title: const Text('Licht'),
                  value: s.on,
                  onChanged: (v) => chain.apply(on: v),
                ),
                ListTile(
                  title: const Text('Helligkeit'),
                  subtitle: Slider(
                    value: s.brightness.toDouble().clamp(0, 100),
                    max: 100,
                    divisions: 20,
                    label: '${s.brightness} %',
                    onChanged: (v) => chain.previewBrightness(v.round()),
                    onChangeEnd: (v) => chain.apply(on: true, brightness: v.round()),
                  ),
                ),
                const Divider(),
                Text('Effekt', style: Theme.of(context).textTheme.titleMedium),
                const SizedBox(height: 8),
                Wrap(spacing: 8, children: [
                  for (final e in Effect.labels.entries)
                    if (e.key != 'alternate' || chain.antiparallel)
                      ChoiceChip(
                        label: Text(e.value),
                        selected: s.effect.type == e.key,
                        onSelected: (_) => chain.apply(
                            on: true,
                            effect: Effect(e.key, periodMs: e.key == 'static' ? null : _period.round())),
                      ),
                ]),
                if (s.effect.type != 'static')
                  ListTile(
                    title: Text('Tempo: ${(_period / 1000).toStringAsFixed(1)} s'),
                    subtitle: Slider(
                      value: _period,
                      min: 500,
                      max: 10000,
                      divisions: 19,
                      onChanged: (v) => setState(() => _period = v),
                      onChangeEnd: (v) => chain.apply(effect: Effect(s.effect.type, periodMs: v.round())),
                    ),
                  ),
                const Divider(),
                // --- Akku
                Text('Akku', style: Theme.of(context).textTheme.titleMedium),
                ListTile(
                  leading: BatteryChip(s.battery),
                  title: Text(s.battery.charging
                      ? 'Lädt'
                      : s.battery.full
                          ? 'Voll (USB)'
                          : s.battery.usb
                              ? 'USB angeschlossen'
                              : s.battery.low
                                  ? 'Akku schwach: Helligkeit begrenzt'
                                  : 'Akkubetrieb'),
                  subtitle: Text('${(s.battery.mv / 1000).toStringAsFixed(2)} V (2 Zellen)'),
                ),
              ],
              const Divider(),
              // --- Timer
              Row(children: [
                Expanded(child: Text('Timer', style: Theme.of(context).textTheme.titleMedium)),
                IconButton(
                  tooltip: 'Timer hinzufügen',
                  icon: const Icon(Icons.add),
                  onPressed: _timers == null || _timers!.length >= 8 ? null : () => _editTimer(null),
                ),
              ]),
              if (_timers == null)
                const ListTile(title: Text('lade …'))
              else if (_timers!.isEmpty)
                const ListTile(title: Text('Keine Timer'))
              else
                for (var i = 0; i < _timers!.length; i++)
                  ListTile(
                    title: Text('${_timers![i].on} – ${_timers![i].off}'),
                    subtitle: Text('${_dayText(_timers![i].days)} · ${_timers![i].brightness} %'),
                    leading: Switch(
                      value: _timers![i].enabled,
                      onChanged: (v) {
                        setState(() => _timers![i].enabled = v);
                        _run(() => chain.client.setTimers(_timers!));
                      },
                    ),
                    trailing: IconButton(
                      icon: const Icon(Icons.delete_outline),
                      onPressed: () {
                        setState(() => _timers!.removeAt(i));
                        _run(() => chain.client.setTimers(_timers!));
                      },
                    ),
                    onTap: () => _editTimer(i),
                  ),
              const Divider(),
              // --- Einstellungen
              Text('Einstellungen', style: Theme.of(context).textTheme.titleMedium),
              ListTile(
                leading: const Icon(Icons.edit),
                title: const Text('Name und Gruppe'),
                subtitle: Text('${chain.name} · ${chain.group.isEmpty ? 'ohne Gruppe' : chain.group}'),
                onTap: _editNameGroup,
              ),
              ListTile(
                leading: const Icon(Icons.cable),
                title: const Text('Kettentyp'),
                subtitle: Text(chain.antiparallel ? 'Antiparallel (zwei Hälften)' : 'Einfach'),
                onTap: () => _run(() async {
                  await chain.client.setConfig({'chain': chain.antiparallel ? 'single' : 'antiparallel'});
                  await chain.refresh();
                }, 'Kettentyp geändert'),
              ),
              ListTile(
                leading: const Icon(Icons.lightbulb_outline),
                title: const Text('Identifizieren'),
                subtitle: const Text('Kette blinkt 3×'),
                onTap: () => _run(chain.client.identify),
              ),
              if (info != null && (!info.paired || info.pairingOpen))
                ListTile(
                  leading: const Icon(Icons.key),
                  title: const Text('Mit diesem Handy koppeln'),
                  subtitle: Text(info.paired ? 'Kopplungsfenster ist offen' : 'Kette ist noch nicht gekoppelt'),
                  onTap: () => _run(() async {
                    await chain.client.pair(context.read<Devices>().key);
                    await chain.refresh();
                  }, 'Gekoppelt'),
                ),
              ListTile(
                leading: const Icon(Icons.restart_alt),
                title: const Text('Neu starten'),
                onTap: () => _run(chain.client.reboot, 'Kette startet neu'),
              ),
              ListTile(
                leading: Icon(Icons.delete_outline, color: Theme.of(context).colorScheme.error),
                title: Text('Kette entfernen', style: TextStyle(color: Theme.of(context).colorScheme.error)),
                subtitle: const Text('Aus der App entfernen oder auf Werkseinstellungen zurücksetzen'),
                onTap: () async {
                  if (await confirmRemoveChain(context, chain) && context.mounted) {
                    Navigator.pop(context);
                  }
                },
              ),
              if (info != null)
                ListTile(
                  dense: true,
                  title: Text('Firmware ${info.fw} · WLAN ${info.rssi} dBm · '
                      '${info.timeSynced ? 'Uhrzeit ok' : 'keine Uhrzeit'}'),
                  subtitle: Text('ID ${info.id}'),
                ),
            ]),
          ),
        );
      },
    );
  }

  static const _dayNames = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];

  String _dayText(List<int> days) {
    if (days.length == 7) {
      return 'täglich';
    }
    return (days.toList()..sort()).map((d) => _dayNames[d - 1]).join(', ');
  }

  Future<void> _editNameGroup() async {
    final name = TextEditingController(text: chain.name);
    final group = TextEditingController(text: chain.group);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Name und Gruppe'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          TextField(controller: name, maxLength: 31, decoration: const InputDecoration(labelText: 'Name')),
          TextField(
              controller: group,
              maxLength: 31,
              decoration: const InputDecoration(labelText: 'Gruppe (z. B. Wohnzimmer)')),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Abbrechen')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Speichern')),
        ],
      ),
    );
    if (ok == true && name.text.trim().isNotEmpty) {
      await _run(() async {
        await chain.client.setConfig({'name': name.text.trim(), 'group': group.text.trim()});
        await chain.refresh();
      });
    }
  }

  Future<void> _editTimer(int? index) async {
    final t = index == null ? LkTimer() : LkTimer.fromJson(_timers![index].toJson());
    final result = await showDialog<LkTimer>(
      context: context,
      builder: (ctx) => _TimerDialog(timer: t, antiparallel: chain.antiparallel),
    );
    if (result == null) {
      return;
    }
    setState(() {
      if (index == null) {
        _timers!.add(result);
      } else {
        _timers![index] = result;
      }
    });
    await _run(() => chain.client.setTimers(_timers!), 'Timer gespeichert');
  }
}

/// Fragt nach, wie die Kette entfernt werden soll, und führt es aus.
/// Gibt true zurück, wenn die Kette entfernt wurde.
Future<bool> confirmRemoveChain(BuildContext context, Chain chain) async {
  final devices = context.read<Devices>();
  final name = chain.name.isEmpty ? chain.id : chain.name;
  final choice = await showDialog<String>(
    context: context,
    builder: (ctx) => AlertDialog(
      title: Text('„$name“ entfernen?'),
      content: const Text(
        'Nur aus der App: Die Kette bleibt eingerichtet und gekoppelt, wird hier aber nicht mehr '
        'angezeigt (unter Einstellungen wieder einblendbar).\n\n'
        'Zurücksetzen: Die Kette vergisst WLAN und Kopplung und startet im Einrichtungsmodus, '
        'z. B. zum Verschenken oder für ein anderes WLAN.',
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Abbrechen')),
        TextButton(onPressed: () => Navigator.pop(ctx, 'hide'), child: const Text('Nur aus der App')),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: Theme.of(ctx).colorScheme.error),
          onPressed: () => Navigator.pop(ctx, 'reset'),
          child: const Text('Zurücksetzen'),
        ),
      ],
    ),
  );
  if (choice == null) {
    return false;
  }
  try {
    await devices.remove(chain, reset: choice == 'reset');
  } catch (e) {
    if (context.mounted) {
      showError(context, e);
    }
    return false;
  }
  if (context.mounted) {
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
        content: Text(choice == 'reset' ? '„$name“ zurückgesetzt und entfernt' : '„$name“ entfernt')));
  }
  return true;
}

class _TimerDialog extends StatefulWidget {
  const _TimerDialog({required this.timer, required this.antiparallel});
  final LkTimer timer;
  final bool antiparallel;

  @override
  State<_TimerDialog> createState() => _TimerDialogState();
}

class _TimerDialogState extends State<_TimerDialog> {
  late LkTimer t = widget.timer;

  TimeOfDay _parse(String s) {
    final p = s.split(':');
    return TimeOfDay(hour: int.parse(p[0]), minute: int.parse(p[1]));
  }

  String _fmt(TimeOfDay d) =>
      '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';

  Future<void> _pick(bool on) async {
    final picked = await showTimePicker(context: context, initialTime: _parse(on ? t.on : t.off));
    if (picked != null) {
      setState(() => on ? t.on = _fmt(picked) : t.off = _fmt(picked));
    }
  }

  @override
  Widget build(BuildContext context) {
    const names = ['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'];
    return AlertDialog(
      title: const Text('Timer'),
      content: SingleChildScrollView(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(title: const Text('An'), trailing: Text(t.on), onTap: () => _pick(true)),
          ListTile(title: const Text('Aus'), trailing: Text(t.off), onTap: () => _pick(false)),
          Wrap(spacing: 4, children: [
            for (var d = 1; d <= 7; d++)
              FilterChip(
                label: Text(names[d - 1]),
                selected: t.days.contains(d),
                onSelected: (v) => setState(() => v ? t.days.add(d) : t.days.remove(d)),
              ),
          ]),
          ListTile(
            title: Text('Helligkeit ${t.brightness} %'),
            subtitle: Slider(
              value: t.brightness.toDouble(),
              min: 1,
              max: 100,
              onChanged: (v) => setState(() => t.brightness = v.round()),
            ),
          ),
          DropdownButton<String>(
            value: t.effect.type,
            isExpanded: true,
            items: [
              for (final e in Effect.labels.entries)
                if (e.key != 'alternate' || widget.antiparallel)
                  DropdownMenuItem(value: e.key, child: Text(e.value)),
            ],
            onChanged: (v) => setState(() => t.effect = Effect(v ?? 'static')),
          ),
        ]),
      ),
      actions: [
        TextButton(onPressed: () => Navigator.pop(context), child: const Text('Abbrechen')),
        FilledButton(
          onPressed: t.days.isEmpty ? null : () => Navigator.pop(context, t),
          child: const Text('OK'),
        ),
      ],
    );
  }
}
