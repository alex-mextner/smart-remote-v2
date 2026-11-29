# FloorHouse and the shared Home Assistant scene

The private dashboard YAML keeps the layout, renderer options, unbound objects and arbitrary extension keys. Opt a card into the shared resource with a stable card `id` and `scene_id`. Set `scene_object_id` on each floor object that should use the shared schematic. These fields survive the existing parser/serializer passthrough. Other cards keep their existing behavior.

The display projects the published schematic into explicitly bound lights and furniture. FloorHouse interprets the shared schematic in floor-grid cells. An LED polyline translates as a unit. Object identity is independent of the label, renderer type and HA entity name. The original dashboard coordinates remain an offline fallback. No conversion between cells and surveyed metres is performed.

Open the card editor and its **Общая сцена** section. **План** edits the object's display rectangle. Drag the handle one rendered cell or enter grid coordinates, then save the scene. **Измерения** edits the position, frame, declared error, source, measurement method, clock and timestamp. Leave Z blank when height is unknown. Changes of frame or dimension involving dependent geometry require explicit full-scene replacement. The existing FloorHouse YAML panel still imports and exports the full card. Scene edits have a separate save button and revision. Nearby plants are read-only and sensor values are filtered by the signed-in user's HA read permissions. A missing value is unavailable. Geometry age can be calculated only for a known clock (Unix epoch seconds use `clock_id: unix`).

The scene draft includes its base snapshot and edits under the dashboard path, card id and scene id. If another client publishes first, reconcile the revision before saving. Reconciliation accepts independent edits and stops on changes to the same geometry. The comparison panel shows the draft and published object. A request already in flight keeps the edits typed afterwards.

## YAML authority in standalone mode

Use this bindings file for a scene provider without a remote or ZHA:

```json
{"scene_only": true, "scene_yaml_file": "private/room-scene.yaml", "remotes": [], "targets": []}
```

1. Export the full current snapshot from `spatial_scene/get` (default projection). On the first installation, provide an explicitly chosen version-one scene with private stable IDs. Save it as the named YAML file under the HA config directory. Never seed real measurements from the synthetic fixture. Use a regular file and JSON-compatible YAML. The adapter rejects duplicate keys, aliases and tags.
2. For migration from an existing standalone JSON provider, unload the entry, preserve a backup of its private `.storage/smart_remote_v2_durable.json`, and verify the YAML document equals the full exported snapshot including revision. Set `scene_yaml_file` and remove `scene_file`. On startup a mismatching durable scene fails closed. A successful first migration writes the authority filename marker to legacy storage. The scene itself lives only in YAML. Existing gateways with persisted sessions or radio sequence reservations require a separate offline migration and cannot opt into this standalone adapter.
3. HA is the sole online writer of that file. The provider checks the current on-disk document, holds an adjacent lock across compare-and-replace, writes and fsyncs the new file and directory, and only then publishes the new revision. A coroutine cancellation during the executor write faults the adapter until reload. No handset or physical service is activated. A repeated runtime save with the same scene does not rewrite YAML.
4. Commit the resulting **private** file to the owner's private git history through the existing sync process. Never place it in the public config repository. This adapter performs no git push. To deploy a version edited in git, unload the provider, preserve the current revision, merge newer changes, advance the revision for changed content and reload. Online out-of-band file writes are unsupported. If drift is detected, the API refuses to overwrite it. Reload after reconciliation. Comments and presentation styles are regenerated; unknown JSON-compatible data and the separate card document are preserved.
5. For rollback, unload, export the latest YAML to a legacy JSON scene, back up the authority marker and restore the private legacy durable file with that exact latest scene. Reconfigure `scene_file` and reload. Never point a legacy integration at an old seed over a newer canonical scene.

The browser client uses the existing authenticated HA session. Raw geometry and private sensor bindings stay on the installation. The synthetic browser harness exercises wide and narrow layouts from `tools/floorhouse-proof`.
