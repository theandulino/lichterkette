import 'package:material_ui/material_ui.dart';
import 'package:provider/provider.dart';

import 'api.dart';
import 'chain_screen.dart';
import 'devices.dart';
import 'group_timers.dart';
import 'settings_screen.dart';
import 'widgets.dart';

class HomeScreen extends StatelessWidget {
  const HomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final devices = context.watch<Devices>();
    final groups = devices.groups;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Lichterketten'),
        actions: [
          IconButton(
              tooltip: 'Aktualisieren', icon: const Icon(Icons.refresh), onPressed: devices.refreshAll),
          IconButton(
            tooltip: 'Einstellungen',
            icon: const Icon(Icons.settings),
            onPressed: () => Navigator.push(
                context, MaterialPageRoute<void>(builder: (_) => const SettingsScreen())),
          ),
        ],
      ),
      body: devices.chains.isEmpty
          ? const _Empty()
          : RefreshIndicator(
              onRefresh: devices.refreshAll,
              child: ListView(
                padding: const EdgeInsets.only(bottom: 24),
                children: [
                  if (devices.chains.length > 1) _GroupHeader(title: 'Alle', group: null),
                  for (final g in groups) ...[
                    _GroupHeader(title: g.isEmpty ? 'Ohne Gruppe' : g, group: g),
                    for (final c in devices.inGroup(g)) _ChainCard(chain: c),
                  ],
                ],
              ),
            ),
    );
  }
}

class _Empty extends StatelessWidget {
  const _Empty();

  @override
  Widget build(BuildContext context) {
    return const Center(
      child: Padding(
        padding: EdgeInsets.all(32),
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          CircularProgressIndicator(),
          SizedBox(height: 24),
          Text('Suche Lichterketten im WLAN …', textAlign: TextAlign.center),
          SizedBox(height: 12),
          Text(
            'Handy und Ketten müssen im selben WLAN sein. Neue Ketten richtest du unter '
            'Einstellungen → Neue Kette einrichten ein.',
            textAlign: TextAlign.center,
          ),
        ]),
      ),
    );
  }
}

/// Kopfzeile einer Gruppe: alle Ketten der Gruppe gemeinsam schalten.
class _GroupHeader extends StatefulWidget {
  const _GroupHeader({required this.title, required this.group});
  final String title;
  final String? group;

  @override
  State<_GroupHeader> createState() => _GroupHeaderState();
}

class _GroupHeaderState extends State<_GroupHeader> {
  double? _brightness;

  @override
  Widget build(BuildContext context) {
    final devices = context.read<Devices>();
    final theme = Theme.of(context);
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 16, 8, 0),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Expanded(child: Text(widget.title, style: theme.textTheme.titleMedium)),
          TextButton(
              onPressed: () => devices.applyGroup(widget.group, on: true), child: const Text('An')),
          TextButton(
              onPressed: () => devices.applyGroup(widget.group, on: false), child: const Text('Aus')),
          IconButton(
            tooltip: 'Timer für die Gruppe',
            icon: const Icon(Icons.alarm),
            onPressed: () => Navigator.push(
                context,
                MaterialPageRoute<void>(
                    builder: (_) => GroupTimersScreen(title: widget.title, group: widget.group))),
          ),
          PopupMenuButton<String>(
            tooltip: 'Effekt für die Gruppe',
            icon: const Icon(Icons.auto_awesome),
            onSelected: (fx) => devices.applyGroup(widget.group, on: true, effectType: fx),
            itemBuilder: (_) => [
              for (final e in Effect.labels.entries) PopupMenuItem(value: e.key, child: Text(e.value)),
            ],
          ),
        ]),
        Slider(
          value: _brightness ?? 50,
          max: 100,
          divisions: 20,
          label: '${(_brightness ?? 50).round()} %',
          onChanged: (v) => setState(() => _brightness = v),
          onChangeEnd: (v) => devices.applyGroup(widget.group, on: true, brightness: v.round()),
        ),
      ]),
    );
  }
}

class _ChainCard extends StatelessWidget {
  const _ChainCard({required this.chain});
  final Chain chain;

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: chain,
      builder: (context, _) {
        final s = chain.state;
        return Card(
          margin: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
          child: InkWell(
            onTap: () => Navigator.push(
                context, MaterialPageRoute<void>(builder: (_) => ChainScreen(chain: chain))),
            onLongPress: () => confirmRemoveChain(context, chain),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 8, 4),
              child: Column(children: [
                Row(children: [
                  Expanded(
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(chain.name.isEmpty ? chain.id : chain.name,
                          style: Theme.of(context).textTheme.titleMedium),
                      if (chain.error != null)
                        Text('nicht erreichbar', style: TextStyle(color: Theme.of(context).colorScheme.error))
                      else if (s != null)
                        Text([
                          Effect.labels[s.effect.type] ?? s.effect.type,
                          if (s.battery.charging)
                            s.battery.chargeMin == null
                                ? 'wird geladen'
                                : 'voll in ${formatDuration(s.battery.chargeMin!)}',
                          if (s.battery.full) 'Akku voll',
                          if (!s.battery.usb && s.on && s.battery.runtimeMin != null)
                            'noch ${formatDuration(s.battery.runtimeMin!)}',
                        ].join(' · ')),
                    ]),
                  ),
                  BatteryChip(s?.battery),
                  Switch(
                    value: s?.on ?? false,
                    onChanged: s == null || chain.busy ? null : (v) => chain.apply(on: v),
                  ),
                ]),
                if (s != null)
                  Slider(
                    value: s.brightness.toDouble().clamp(0, 100),
                    max: 100,
                    divisions: 20,
                    label: '${s.brightness} %',
                    onChanged: (v) => chain.previewBrightness(v.round()),
                    onChangeEnd: (v) => chain.apply(on: true, brightness: v.round()),
                  ),
              ]),
            ),
          ),
        );
      },
    );
  }
}
