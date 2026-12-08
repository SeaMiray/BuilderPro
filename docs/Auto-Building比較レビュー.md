# BuilderPro と Auto-Building 1.2.6 の比較レビュー（2026年12月6日）

## 総合判定

**現時点（BuilderPro 0.4.29）は、購入版 Auto-Building 1.2.6 以上の出来には達していない。**

| 項目 | BuilderPro 0.4.29 | 購入版 Auto-Building 1.2.6 |
|---|---|---|
| 規模 | `extension/` 35ファイル 10,174行、`tests/` 33本 4,628行 | Python 1本 2,294行（31パネル・6オペレーター）＋ [Start.blend](../Auto_Building/autobuilding/assets/Auto-Building_1.2.6_Start.blend) 2.25 MB（GNグループ68・3,835ノード。`GN_Auto-Building` 505ノード・入力374、`GN_Auto-Base_New` 192ノード） |
| Blender 5.2.0 LTS | 既存テスト33本すべて PASS | 登録は成功。ただしNパネルの入力参照と `ApplyModifier` が `TypeError`。読込時にノードリンク修復警告 |
| 実装方式 | Python でメッシュ生成＋薄い Geometry Nodes インスタンサ | Geometry Nodes 主体 |

### すでに上回っている領域

- Blender 5.2 LTS への対応と自動テスト基盤。
- 日本の木造住宅の部材。和瓦・立平、小屋組（垂木・母屋・棟木・隅木・谷木・軒桁）、軒天、雨どい一式、幕板、ポーチ、デッキ、通気口、土台下通気水切り。
- 街区一括生成（最大100棟）と3Dビューの専用プレビュー。
- 建物ごとの所有IDによる非破壊管理と、一括適用・取消の Undo。
- Auto-Building からの移管機能。
- 滑らかな曲線へのメッシュ曲げと非平面クワッドへの曲面開口（[edge_bending.py](../extension/edge_bending.py)、[warping.py](../extension/warping.py)）。

### 及んでいない領域

- 既存部品を使った壁の配置（原点付き部品・複数バリエーション）に致命的な不具合がある。
- 操作画面が分断され、設計書の「役割行にまとめた組み立て画面」に届いていない。
- 編集中のリアルタイム応答が遅い（実測で約3〜4.5倍）。
- 壁の全面デフォーム、カーブ断面、縁飾りの壁ブーリアン、屋根のタイル乱数・モジュラー屋根、自動支持材、Auto-Base 相当の3D素体生成が未実装。
- 付属の作例・向きチェッカーがない。

## 領域別の比較

| # | 領域 | 判定 | 根拠 |
|---|---|---|---|
| 1 | Blender 5.2 LTS 互換性・データ安全性 | BuilderPro 優位 | 購入版は `modifiers['GN_Auto-Building']['Input_103'] = True` が `TypeError`（[該当行](../Auto_Building/autobuilding/__init__.py#L222)）。`Update`・`CleanUp` はファイル全体のノード・マテリアルを走査する |
| 2 | 導入・スターター体験 | Auto-Building 優位 | 1クリックで開始素体・13コレクションの作例・OrientationChecker・説明ラベル・Auto-Base を追加できる。BuilderPro は単一平面の **Create footprint** のみ |
| 3 | UI・操作の一貫性 | Auto-Building 優位 | 購入版は Nパネルの階層に全設定が並ぶ。BuilderPro は別ダイアログ15個以上、F3専用コマンド、整数スロット1〜88 |
| 4 | 編集中の更新速度・前段モディファイア | Auto-Building 優位 | 下記ベンチマーク。BuilderPro は生メッシュを直接読むので前段モディファイアの結果を使えない |
| 5 | 壁の配置・変形・開口 | Auto-Building 優位 | 購入版は Deform、Random Mirror、Offset Y/Random、Ignore Wall Incline、Center Origin、Inside Boolean Faces、自動UV。BuilderPro は下記 P0・P1 の欠落 |
| 6 | 縁飾り・トリム・断面 | Auto-Building 優位 | 購入版は Curve 断面、`Use Wall Booleans`、Top Edge、Roof Crease、軸別スケール。BuilderPro は単一面メッシュのみ、壁ブーリアンなし。曲げ配置は独自の強み |
| 7 | 屋根 | 一長一短 | 購入版は陸屋根パラペット、タイルのランダム・グリッド種別、軒延長、Roof Crease、Modular Roof 4種。BuilderPro は和瓦、小屋組、谷板金、軒天、雨どい（勾配・集水器・エルボ・金具・干渉回避・手動移設）で優位 |
| 8 | 基礎・支持材・外装装飾 | 一長一短 | 購入版は底面から基礎を自動生成、張り出しへ支持材を自動配置、MinZ/MaxZ・対象壁・ブーリアン付きの外装装飾。BuilderPro は通気水切り・基礎ガラリ・下屋柱脚で優位だが、手作り素体では全て手動指定 |
| 9 | 内装 | 一長一短 | 購入版は外壁厚み・内壁面・2Dの部屋割り・ブーリアン連携。BuilderPro は床・間仕切りガイド、建具スロット61、家具の寸法・天井高さ検査が精密。外壁厚み・内壁面・家具の回転は未実装 |
| 10 | 素体生成・街区 | 方向性が違う | 購入版 Auto-Base は複雑な3D素体を生成。BuilderPro は昭和・平成の街並み100棟を一括生成できるが、3D素体の自動生成はない |
| 11 | 確定・書き出し | 同等〜劣後 | どちらも1メッシュへ実体化。設計書の「共有メッシュを保つ確定」は未実装で、`builderpro.bake` は Nパネルにも出ない |
| 12 | 既存資産からの移管 | BuilderPro 優位 | 購入版の面指定・辺・基礎・支持材・床・間仕切りを移管できる。ただし後述の不具合あり |

## 実測（Blender 5.2.0 LTS・同一PC）

`Auto-Building_EXAMPLE`（42頂点・36面）の同じ頂点を X 方向に 0.01 m 往復し、更新からビューレイヤー更新完了までを測った。先頭2回を除く20回の値。描画は含まない。

| 条件 | 中央値 | P95 | 追加の待ち |
|---|---:|---:|---|
| Auto-Building 1.2.6（インスタンス1,246） | 27.09 ms | 29.62 ms | なし |
| BuilderPro 0.4.29 の組み立てプレビュー（移管後、インスタンス63） | 85.78 ms | 113.06 ms | 最大100 ms（`INTERVAL = 0.10`） |
| 同上＋埋め込みブーリアンカッター窓6枚 | 123.19 ms | 148.98 ms | 最大100 ms |

[設計方針](./初期調査と設計方針.md)の仮目標（窓一枚の変更で P95 100 ms 以下）を、移管した作例ですでに超えている。窓の切り抜きは面ごとに一時オブジェクトを作り、毎回 `evaluated_depsgraph_get()` を呼ぶ（[cutters.py](../extension/cutters.py#L143-L171)）。プレビューは100 ms 周期のタイマーで再生成する（[assembly_preview.py](../extension/assembly_preview.py#L18)）。

## 未達項目

### P0（購入版の代わりに使えない）

1. **原点がずれた既存部品が壊れる。**
   - 再現: Auto-Building の `Temp Windows`（位置 `(0, -6.33, 0)`）を座標規約 Auto-Building・`ID_Boolean` カッターで Wall A に割り当てて生成した。**窓が0個**になった。`Fit window modules` を有効にすると `scale = (1.626, 1.0, 0.106)` に潰れた。`Temp_Windows` を原点 `(0, 0, 0)` へ動かすと4個とも正常に置かれた。
   - 同じ部品を移管で使った場合も窓の縦倍率が `0.057` になった。
   - 原因: 壁スロットでは `Reset Children` を使わず（[modules.py](../extension/modules.py#L118-L125)）、計測も `matrix_world` のまま行う（[warping.py](../extension/warping.py#L126)、[modules.py](../extension/modules.py#L204-L206)）。さらに開口サイズを `2 * max(abs(...))` と原点対称で求めるので、底面原点の扉は高さが2倍と判定される（[geometry.py](../extension/geometry.py#L167-L170)、[shell.py](../extension/shell.py#L48-L49)）。
2. **壁のコレクションから候補を選べない。**
   - 再現: 2オブジェクトのコレクションを Wall A に割り当て、4面で生成した。**8個（全面に全オブジェクトが重なる）**になった。
   - 縁飾りには「名前順・シード乱数」があるが、壁には `anchor_variants` が設定されず `Pick Instance` も使われない（[modules.py](../extension/modules.py#L121-L125)、[shell.py](../extension/shell.py)）。
3. **操作画面が設計書に届いていない。**
   - Nパネルは独立ダイアログを起動するボタンの羅列（[ui.py](../extension/ui.py#L540-L607)）。設計書の「役割行に部品と配置設定を並べる」「辺のクリース値・判定方向・混在選択の表示」がない。
   - `Bind Module Collection` は F3 専用で、編集モードでは使えない（[modules.py](../extension/modules.py#L318)）。窓のカッター・断面の登録に必須。
   - `Wall slot layout` は役割名でなく整数 `1..83` を入力させ、不正な番号は実行時にしか弾かない（[wall_layout.py](../extension/wall_layout.py#L64)）。
   - 組み立てプレビュー中は **Configure building** が出ず、`poll` でも拒否されるため（[ui.py](../extension/ui.py#L558-L575)、[__init__.py](../extension/__init__.py#L711-L716)）、確認しながら屋根・基礎・内装・窓フィット・シードを調整できない。
   - `Shift+E` のクリースは、先に **Set trim channel** か Trim の登録を行わないと無視される（[edge_modules.py](../extension/edge_modules.py#L290)）。再現: 辺を全て `0.25` にした立方体から生成しても、縁飾りは0件で警告も出なかった。
   - `builderpro.bake`、`bind_module`、`tag_wall`、`tag_roof`、`move_drain`、`generate_district`、`lock_district_lots` は画面の導線がない。
4. **編集中の応答が遅い。** 上の実測の通り約3〜4.5倍で、前段モディファイアの結果も使えない。

### P1（購入版との機能差）

1. **付属の作例・向きチェッカーがない。** 内蔵部品はUVなしで、扉・柱・縁飾り・家具がない。手作り素体で選べる標準部品は通気口3種だけ（[modules.py](../extension/modules.py#L304-L309)）。
2. **壁の Deform と配置オプションがない。** Random Mirror、Offset Y、Offset Random（シード付き）、Ignore Wall Incline、Center Origin、Keep Inside Boolean Faces。変形は非平面の凸四角形に限る（[shell.py](../extension/shell.py#L202-L204)）。
3. **縁飾りの機能不足。** Curve 断面を受けない（単一面メッシュのみ、[edge_modules.py](../extension/edge_modules.py#L82-L98)）。縁飾りを壁の開口で切り抜けない。曲げ配置は45°を超える角で途切れ、建物の90°角を回れない（[edge_modules.py](../extension/edge_modules.py#L171)）。標準クリースに Top Edge がない（[edge_modules.py](../extension/edge_modules.py#L302)）。
4. **屋根の表現力不足。** 手作り陸屋根のパラペット自動生成、タイルの乱数・千鳥配置、軒延長、Modular Roof がない。凹多角形の寄棟もない（[polygon_roofs.py](../extension/polygon_roofs.py#L114-L115)）。手作り屋根は軒天も生成しない。
5. **基礎・支持材・装飾・内装が手動中心。**
   - 基礎は全辺が同じ高さ（1 mm 以内）でないと生成できない。段差・地形に追従しない（[foundations.py](../extension/foundations.py#L67-L68)）。
   - 支持材の自動検出がない。
   - 外装装飾に高さ範囲・対象壁・ブーリアンがない。
   - 自動の床抽出は閉じた多様体に限る（[interior_sections.py](../extension/interior_sections.py#L111-L113)）。庇やバルコニーで辺が3面に共有されると失敗する。
   - 外壁厚み・内壁面・家具の回転・ばらつきがない。
6. **敷地モードと手作り素体モードが分断している。**
   - **Create editable copy** は店舗の店先・玄関ポーチ・デッキ・幕板・軒天・通気口・陸屋根排水・手動の竪樋位置を引き継がない（[assembly_transfer.py](../extension/assembly_transfer.py#L23-L173)）。
   - 敷地モードでカスタム窓を設定すると、玄関・店先・バルコニー・ポーチ・デッキ・昭和平成の装飾が出なくなる（[geometry.py](../extension/geometry.py#L335-L397)）。
7. **Auto-Base 相当の3D素体生成がない。** 街区は矩形の敷地を1列に並べる方式のみ。
8. **共有メッシュを保つ確定がない。** [設計方針](./初期調査と設計方針.md)の項目だが、`builderpro.bake` は全インスタンスを1メッシュに実体化する（[__init__.py](../extension/__init__.py#L910-L943)）。

### P2（コード監査で見つかった個別の不具合）

1. 開口を切った手作り壁面で、元のUVとスムーズ設定が失われる（[shell.py](../extension/shell.py#L242-L281)、[geometry.py](../extension/geometry.py#L139-L158)）。
2. ソリッドカッターを使う面だけ厚み 18 cm の閉じた角柱になり、隣の厚み0の壁と食い違う（[cutters.py](../extension/cutters.py#L143-L177)）。
3. **Set trim channel** の `CLEAR` でも `NATIVE_TRIMS = True` を書き込み、既存のクリースを縁飾りとして拾い始める（[edge_modules.py](../extension/edge_modules.py#L426-L431)）。
4. 曲げ配置は端の座標をクランプするので、はみ出した形状が端面に潰れる（[edge_bending.py](../extension/edge_bending.py#L115)）。名前順・乱数選択では全候補の範囲を合算し、細い候補の間隔・伸縮がずれる（[edge_modules.py](../extension/edge_modules.py#L101-L116)）。
5. 内蔵の引き違いサッシは框の幅を正規化座標で作るため、横長に伸ばすと縦框だけ太くなる（[facade_kits.py](../extension/facade_kits.py#L144-L158)、[geometry.py](../extension/geometry.py#L401-L402)）。
6. 片流れ屋根の勾配方向が、矩形と非矩形で一致しない場合がある（[geometry.py](../extension/geometry.py#L1061-L1072)、[polygon_roofs.py](../extension/polygon_roofs.py#L158)）。
7. **Set Selected Wall Slots** が上限8で、壁 I・J（82・83）を指定できない（[modules.py](../extension/modules.py#L397)）。
8. 設置方式が **Wall surface** のとき、画面で隠れた `opening_width`・`opening_height` が窓フィット有効時にまだスケールへ効く（[wall_layout.py](../extension/wall_layout.py#L124-L127)、[shell.py](../extension/shell.py#L221-L226)）。
9. 手作りの陸屋根でも設定画面が勾配屋根扱いになり、陸屋根排水の項目が出ない（[building_ui.py](../extension/building_ui.py#L66)）。
10. 手動の `POST` 支持材は向きが固定（[supports.py](../extension/supports.py#L52)）。家具の格子間隔が最大候補に引きずられる（[interiors.py](../extension/interiors.py#L118-L119)）。スロット15〜26（軒瓦・棟瓦・外装部品）は差し替えられない（[modules.py](../extension/modules.py#L35-L40)）。**Shell edge layout** はスロット9・10・49〜51でコレクション欄を出さない（[edge_modules.py](../extension/edge_modules.py#L503-L504)）。
11. 移管の不具合。
    - 回転したオブジェクトでは、辺の分類にローカル座標と法線を使う（[migration.py](../extension/migration.py#L225-L231)）。
    - `ID_Boolean` がなく `Use Boolean ?` が無効の窓が、壁面取付に変換されない（[migration.py](../extension/migration.py#L136-L139)）。
    - 開口寸法の計測がオブジェクトのスケールを無視する（[migration.py](../extension/migration.py#L94)）。
    - 屋根・壁の仕上げが旧属性の形式のまま（[migration.py](../extension/migration.py#L374-L375)）。
    - 作例の移管では wall A–C の窓と扉コレクションが BuilderPro 内蔵のアルミサッシに置き換わり、32辺は「コレクションか断面が未設定」となる（`unbound_edges = 32`）。
12. 街区プレビューの選択枠が、描画のたびに `evaluated_depsgraph_get()` を呼ぶ（[ui.py](../extension/ui.py#L278)）。

## 確認した範囲と未確認の範囲

- 実行確認: BuilderPro の既存テスト33本（Blender 5.2.0）、購入版の登録と作例の評価、上記のベンチマークと再現手順、Blender 5.0.1 での **Configure building**（生成）と **Create Editable Mesh Copy**（確定）。
- 購入版の機能比較はスターター .blend のノード入力と UI スクリプトの調査による。最新版（ベータ版を含む）は未照合。
- 見た目（接写レンダー・斜光・UV の伸び）の比較は行っていない。

## 購入版を超えるまでの進め方（提案）

1. **ブロッカーの解消。** 部品の原点リセットと範囲の計測、壁のバリエーション選択（順番・シード乱数・反転）、Nパネルの統合組み立て画面（スロット番号の隠蔽、辺のクリース状態表示、プレビュー中の設定変更とカッター登録）、P2 の不具合修正。
2. **機能の同等化。** 壁の Deform と配置オプション、縁飾りの壁ブーリアンと Top Edge・90°角、手作り陸屋根のパラペット、屋根タイルの乱数・Modular Roof、スターター素体と作例、共有メッシュを保つ確定。
3. **性能と差別化。** 窓切り抜きの高速化（目標 P95 50 ms 未満、タイマー依存の低減）、前段モディファイアの結果の利用、Auto-Base 相当の3D素体生成、敷地モードと手作り素体モードの統合。
