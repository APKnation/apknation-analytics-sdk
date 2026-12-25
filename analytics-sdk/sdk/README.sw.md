# Analytics SDK

Uchambuzi wa mauzo na website kwa biashara yoyote: bidhaa zinazouzika na zisizouzika, faida na hasara
kwa kila bidhaa, wageni na utabiri wa siku 14.

Bure kwa miezi 2 tangu utume data ya kwanza; baada ya hapo huduma inasimama hadi ulipe (error `HTTP 402`). Mauzo ambayo hayajatumwa yanasubiri kwenye queue.

[Read in English](README.md)

## Chagua njia yako

| Ulicho nacho | Tumia |
|---|---|
| Huna developer | [Excel / CSV](#excel--csv) |
| REST API ya bidhaa na oda | [Usawazishaji wa moja kwa moja](#usawazishaji-wa-moja-kwa-moja) |
| Code ya Node.js au NestJS | [recordSale](#nodejs-na-nestjs) |
| Python (Django, Flask, FastAPI) | [Python](#python) |
| PHP, Java, C#, Go n.k. | [HTTP API](README.md#http-api) |

## Kabla ya kuanza
1. Pata **anwani ya server** kutoka kwa mtoa huduma (hapa: `https://analytics.example.com`).
2. Fungua akaunti, nenda **Unganisha**, nakili **API key** yako. Inaonyeshwa mara moja.
3. Weka key kwenye server yako tu, kamwe si kwenye code ya browser au simu.

## Excel / CSV
Ingia, fungua **Pakia data**. Mstari wa kwanza ni majina ya columns; `.xlsx` au `.csv`, mwisho MB 5 / mistari 20,000.

1. Pakia **bidhaa** (jina, bei, gharama ya kununua). Bila gharama hakuna faida.
2. Pakia **mauzo** (tarehe, bidhaa, idadi, bei au jumla, namba ya risiti). Mstari mmoja ni bidhaa moja.
3. Hakiki columns na mpangilio wa tarehe kabla ya kupakia.

## Kusakinisha
Unahitaji Node.js 18+. Mtoa huduma atakupa `apknation-analytics-sdk-0.1.0.tgz`.

```bash
npm install ./apknation-analytics-sdk-0.1.0.tgz
```

## Usawazishaji wa moja kwa moja
```bash
npx apknation-analytics-sdk init      # inatengeneza analytics.config.json
export ANALYTICS_KEY=ak_... # au ndani ya .env (Node 20.12+)
npx apknation-analytics-sdk check     # inapima key na majina ya fields; haitumi data yako
npx apknation-analytics-sdk start     # iache ikiendelea kwa systemd, pm2 au Docker
```
Kwenye `analytics.config.json` weka `endpoint`, URL zako mbili, na majina ya fields zako kwenye `map`.
Ukihitaji, tumia `dataPath` (orodha iko wapi), `pageParam` (kurasa), `sinceParam` (zilizobadilika tu)
na `headers`. Siri ziandikwe kama `${JINA}`.

## Node.js na NestJS
Mifano iko kwenye [README ya Kiingereza](README.md#nodejs). Ita `recordSale` baada ya kuhifadhi mauzo.
Haitoi error, kwa hiyo checkout haizuiliwi. Weka `queueFile` ili mauzo yasiyotumwa yasipotee.

## Onyesha takwimu ndani ya app yako
```ts
const deep = await analytics.report('advanced', { from: '2026-01-01', to: '2026-01-31', tz: 'Africa/Nairobi' });
```
Ripoti: `summary`, `advanced` (ulinganisho, makundi ya ABC, bidhaa zinazopanda na kushuka, zinazonunuliwa
pamoja, siku na saa bora), `visitors`, `insights`, `forecast`. Iite kwenye server yako tu; inatumia API key.

Server isipopatikana, mauzo hadi 10,000 yanahifadhiwa (`maxQueue`) na kutumwa kwa mafungu baadaye.

## Kupata API key
`npx apknation-analytics-sdk init` inauliza anwani ya server, email yako na jina la biashara, kisha key
inatumwa kwa email yako. Endesha `npx apknation-analytics-sdk key` kuomba tena. Email yenye akaunti tayari
haipewi key mpya: itengeneze kwenye dashboard, sehemu ya **Unganisha**.

## Python
Nakili `analytics_client.py` kwenye project yako; [mfano uko hapa](README.md#python).
Mauzo yasiyotumwa hubaki kwenye `.analytics-queue.json`; yatume kwa `flush()`.

## Wageni wa website
Nakili snippet kutoka **Unganisha**. Haitumii cookies. Weka `data-product-id="A"` kwenye ukurasa wa bidhaa,
na uite `analyticsTrack('add_to_cart', 'A')` mteja anapoongeza kwenye cart.

## Sheria
- Kutuma tena oda yenye `id` ileile kunaibadilisha. Kufuta: itume tena na `"status": "cancelled"`.
- Oda zenye status cancelled, refunded, failed au pending hazihesabiwi. Refund ya sehemu haitumiki bado.
- `discount` ni ya mstari mzima, si kwa kila kimoja.
- Sarafu moja kwa akaunti. Rekodi unazofuta kwako hazigunduliwi.
- Utabiri unahitaji historia ya angalau siku 28.

## Matatizo
| Ujumbe | Suluhisho |
|---|---|
| `HTTP 401` | API key si sahihi au haijakamilika |
| `HTTP 422` | Field inakosekana au aina yake si sahihi |
| `endpoint must use https` | `http` inaruhusiwa kwa `localhost` tu |
| `response is not a list` | Weka `dataPath` |
