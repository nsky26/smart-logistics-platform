/* RuralLogix — Simple, Multi-Language (EN / TE / HI) Frontend */

let currentLang = "en";
let selectedScenario = "vja_gnt_tnl";
let currentRoute = null;
let currentCost = null;
let currentDispatch = null;
let lastTrackingMode = null; // "live" | "stale"
let lastTrackingCoords = { lat: 16.5062, lng: 80.6480, speed: 35 };
let map = null;
let mapLayer = null;

const I18N = {
  en: {
    brandTitle: "RuralLogix",
    brandSub: "Simple Village-to-City Delivery Planner",
    apiDocs: "API Docs",
    step1: "Enter Delivery",
    step2: "Pick Route & Price",
    step3: "Approve Dispatch",
    step4: "Live Tracking",
    badgeStep1: "Step 1",
    badgeStep2: "Step 2",
    badgeStep4: "Step 4",
    card1Title: "What would you like to send?",
    card1Help: "Choose a quick example below or type your own delivery request.",
    pill3Stop: "🌶️ Vijayawada → Guntur & Tenali (3 Stops)",
    pillDup: "📍 Duplicate Village Test (Gollapudi)",
    pillNarrow: "🚜 Narrow Village Road (Pedakakani)",
    noteLabel: "Your Delivery Note (Optional)",
    btnFind: "Find Best Route & Price →",
    btnFinding: "Finding best route...",
    card2Title: "Best Route & Price Found",
    statDistLabel: "Total Distance",
    statTimeLabel: "Estimated Time",
    statPriceLabel: "Total Price (with GST)",
    chkConfirm: "e-Way Bill & Local Road Confirmed",
    btnApprove: "✓ Approve & Start Live Tracking",
    card3Title: "Live Truck Status",
    statusWord: "Status:",
    btnPing: "📍 Update Truck Location",
    btnLostGps: "📶 Test Lost GPS Signal",
    mapTitle: "Live Route Map",
    mapLegend: "● Start   ● Stops",
    mapEmpty: "Click \"Find Best Route & Price\" to see your stops on the map.",
    footerPowered: "Powered by 7 Coordinated Logistics Agents",
    btnTechToggle: "Show/Hide Technical Summary",
    techTitle: "System Health & Activity",
    sysReady: "● System Ready",
    sysCheckDb: "● Check DB",
    sysOffline: "● Offline",
    minsWord: "mins",
    startWord: "Start",
    fromPrev: "km from previous",
    transporterWord: "Transporter",
    routeNoteWord: "Route Note",
    routeNoteDesc: "Safe paved highway & state road route selected. Estimated savings:",
    disambigTitle: "We need your help!",
    disambigDesc: "There is more than one village named",
    disambigFoot: "We never guess locations — please select the exact district.",
    narrowTitle: "This truck cannot safely enter the village road:",
    suggestedAlts: "Suggested Alternatives:",
    liveStatus: "Live GPS Active — Truck Moving Smoothly",
    liveDetail: (lat, lng, sp) => `Current location: (${lat.toFixed(4)}, ${lng.toFixed(4)}) at ${sp} km/h.`,
    staleStatus: "GPS Signal Temporarily Lost (Last Location Saved)",
    staleDetail: "We kept the last known location and active route without assuming the truck stopped.",
    notes: {
      vja_gnt_tnl: "Send 5 boxes of avakaya pickle and spices from Vijayawada & Mangalagiri to Guntur & Tenali",
      disambig: "Pick up 200 kg from Gollapudi village and deliver to Guntur Mirchi Yard",
      narrow_road: "Send 800 kg using a large Eicher 14ft truck from Pedakakani unpaved village road to Vijayawada",
    },
  },
  te: {
    brandTitle: "రూరల్‌లాజిక్స్ (RuralLogix)",
    brandSub: "గ్రామం నుండి నగరానికి సులభమైన డెలివరీ ప్లానర్",
    apiDocs: "API డాక్స్",
    step1: "వివరాలు నమోదు",
    step2: "మార్గం & ధర",
    step3: "డిస్పాచ్ ఆమోదం",
    step4: "లైవ్ ట్రాకింగ్",
    badgeStep1: "దశ 1",
    badgeStep2: "దశ 2",
    badgeStep4: "దశ 4",
    card1Title: "మీరు ఏమి పంపాలనుకుంటున్నారు?",
    card1Help: "క్రింది ఉదాహరణను ఎంచుకోండి లేదా మీ డెలివరీ వివరాలు టైప్ చేయండి.",
    pill3Stop: "🌶️ విజయవాడ → గుంటూరు & తెనాలి (3 స్టాప్‌లు)",
    pillDup: "📍 ఒకే పేరు గల గ్రామం (గొల్లపూడి)",
    pillNarrow: "🚜 ఇరుకైన గ్రామ రహదారి (పెదకాకాని)",
    noteLabel: "మీ డెలివరీ నోట్ (ఐచ్ఛికం)",
    btnFind: "ఉత్తమ మార్గం & ధర చూడండి →",
    btnFinding: "మార్గం వెతుకుతున్నాము...",
    card2Title: "ఉత్తమ మార్గం & ధర లభించింది",
    statDistLabel: "మొత్తం దూరం",
    statTimeLabel: "అంచనా సమయం",
    statPriceLabel: "మొత్తం ధర (GST తో)",
    chkConfirm: "ఇ-వే బిల్లు & గ్రామ రహదారి నిర్ధారించబడింది",
    btnApprove: "✓ ఆమోదించి లైవ్ ట్రాకింగ్ ప్రారంభించండి",
    card3Title: "లైవ్ ట్రక్ స్థితి",
    statusWord: "స్థితి:",
    btnPing: "📍 ట్రక్ లొకేషన్ అప్‌డేట్ చేయండి",
    btnLostGps: "📶 GPS సిగ్నల్ పోయినట్లు పరీక్షించండి",
    mapTitle: "లైవ్ రూట్ మ్యాప్",
    mapLegend: "● ప్రారంభం   ● స్టాప్‌లు",
    mapEmpty: "మ్యాప్‌లో స్టాప్‌లను చూడటానికి \"ఉత్తమ మార్గం & ధర చూడండి\" పై క్లిక్ చేయండి.",
    footerPowered: "7 సమన్వయ లాజిస్టిక్స్ ఏజెంట్లచే నిర్వహించబడుతోంది",
    btnTechToggle: "సాంకేతిక వివరాలు చూపించు/దాచు",
    techTitle: "సిస్టమ్ ఆరోగ్యం & కార్యకలాపాలు",
    sysReady: "● సిస్టమ్ సిద్ధంగా ఉంది",
    sysCheckDb: "● డేటాబేస్ తనిఖీ",
    sysOffline: "● ఆఫ్‌లైన్",
    minsWord: "నిమిషాలు",
    startWord: "ప్రారంభం",
    fromPrev: "కి.మీ మునుపటి నుండి",
    transporterWord: "ట్రాన్స్‌పోర్టర్",
    routeNoteWord: "మార్గం గమనిక",
    routeNoteDesc: "సురక్షితమైన హైవే & రాష్ట్ర రహదారి ఎంచుకోబడింది. అంచనా ఆదా:",
    disambigTitle: "మీ సహాయం అవసరం!",
    disambigDesc: "ఈ పేరుతో ఒకటి కంటే ఎక్కువ గ్రామాలు ఉన్నాయి:",
    disambigFoot: "మేము తప్పు లొకేషన్ ఎంచుకోము — దయచేసి సరైన జిల్లాను ఎంచుకోండి.",
    narrowTitle: "ఈ పెద్ద ట్రక్ గ్రామ రహదారిలోకి సురక్షితంగా వెళ్లలేదు:",
    suggestedAlts: "సూచించిన ప్రత్యామ్నాయాలు:",
    liveStatus: "లైవ్ GPS సక్రియంగా ఉంది — ట్రక్ సాఫీగా వెళ్తోంది",
    liveDetail: (lat, lng, sp) => `ప్రస్తుత లొకేషన్: (${lat.toFixed(4)}, ${lng.toFixed(4)}) వేగం ${sp} కి.మీ/గం.`,
    staleStatus: "GPS సిగ్నల్ తాత్కాలికంగా నిలిచింది (చివరి లొకేషన్ సేవ్ చేయబడింది)",
    staleDetail: "ట్రక్ ఆగిపోయిందని భావించకుండా చివరి లొకేషన్ మరియు రూట్‌ను సురక్షితంగా ఉంచాము.",
    notes: {
      vja_gnt_tnl: "విజయవాడ & మంగళగిరి నుండి గుంటూరు & తెనాలికి 5 బాక్సుల ఆవకాయ పచ్చడి పంపాలి",
      disambig: "గొల్లపూడి గ్రామం నుండి 200 కిలోలు గుంటూరు మిర్చి యార్డ్‌కు పంపాలి",
      narrow_road: "పెదకాకాని మట్టి రోడ్డు నుండి విజయవాడకు పెద్ద ఐషర్ 14ft ట్రక్‌లో 800 కిలోలు పంపాలి",
    },
  },
  hi: {
    brandTitle: "रूरललॉजिक्स (RuralLogix)",
    brandSub: "गाँव से शहर तक आसान डिलीवरी प्लानर",
    apiDocs: "API डॉक्स",
    step1: "डिलीवरी दर्ज करें",
    step2: "रूट और कीमत चुनें",
    step3: "डिस्पैच स्वीकृत करें",
    step4: "लाइव ट्रैकिंग",
    badgeStep1: "चरण 1",
    badgeStep2: "चरण 2",
    badgeStep4: "चरण 4",
    card1Title: "आप क्या भेजना चाहते हैं?",
    card1Help: "नीचे एक उदाहरण चुनें या अपना डिलीवरी संदेश लिखें।",
    pill3Stop: "🌶️ विजयवाड़ा → गुंटूर और तेनाली (3 स्टॉप)",
    pillDup: "📍 एक नाम वाले दो गाँव (गोल्लापुडी)",
    pillNarrow: "🚜 संकरी गाँव की सड़क (पेदाकाकानी)",
    noteLabel: "आपका डिलीवरी नोट (वैकल्पिक)",
    btnFind: "सर्वोत्तम रूट और कीमत खोजें →",
    btnFinding: "सर्वोत्तम रूट खोजा जा रहा है...",
    card2Title: "सर्वोत्तम रूट और कीमत मिल गई",
    statDistLabel: "कुल दूरी",
    statTimeLabel: "अनुमानित समय",
    statPriceLabel: "कुल कीमत (GST सहित)",
    chkConfirm: "ई-वे बिल और स्थानीय सड़क की पुष्टि हो गई",
    btnApprove: "✓ स्वीकृत करें और लाइव ट्रैकिंग शुरू करें",
    card3Title: "लाइव ट्रक स्थिति",
    statusWord: "स्थिति:",
    btnPing: "📍 ट्रक लोकेशन अपडेट करें",
    btnLostGps: "📶 GPS सिग्नल खोने का परीक्षण करें",
    mapTitle: "लाइव रूट मैप",
    mapLegend: "● शुरुआत   ● स्टॉप",
    mapEmpty: "मैप पर स्टॉप देखने के लिए \"सर्वोत्तम रूट और कीमत खोजें\" पर क्लिक करें।",
    footerPowered: "7 समन्वित लॉजिस्टिक्स एजेंट्स द्वारा संचालित",
    btnTechToggle: "तकनीकी विवरण दिखाएं/छिपाएं",
    techTitle: "सिस्टम स्वास्थ्य और गतिविधि",
    sysReady: "● सिस्टम तैयार है",
    sysCheckDb: "● डेटाबेस जांचें",
    sysOffline: "● ऑफ़लाइन",
    minsWord: "मिनट",
    startWord: "शुरुआत",
    fromPrev: "किमी पिछले स्टॉप से",
    transporterWord: "ट्रांसपोर्टर",
    routeNoteWord: "रूट नोट",
    routeNoteDesc: "सुरक्षित पक्का हाईवे और स्टेट रोड चुना गया। अनुमानित बचत:",
    disambigTitle: "हमें आपकी मदद चाहिए!",
    disambigDesc: "इस नाम के एक से अधिक गाँव मौजूद हैं:",
    disambigFoot: "हम कभी अनुमान नहीं लगाते — कृपया सही जिला चुनें।",
    narrowTitle: "यह बड़ा ट्रक गाँव की संकरी सड़क पर सुरक्षित नहीं जा सकता:",
    suggestedAlts: "सुझाए गए विकल्प:",
    liveStatus: "लाइव GPS सक्रिय — ट्रक सुचारू रूप से चल रहा है",
    liveDetail: (lat, lng, sp) => `वर्तमान स्थान: (${lat.toFixed(4)}, ${lng.toFixed(4)}) गति ${sp} किमी/घंटा।`,
    staleStatus: "GPS सिग्नल अस्थायी रूप से खो गया (अंतिम स्थान सुरक्षित)",
    staleDetail: "हमने ट्रक रुका हुआ माने बिना अंतिम ज्ञात स्थान और सक्रिय रूट को सुरक्षित रखा है।",
    notes: {
      vja_gnt_tnl: "विजयवाड़ा और मंगलगिरी से गुंटूर और तेनाली के लिए 5 बॉक्स अचार भेजना है",
      disambig: "गोल्लापुडी गाँव से 200 किलो सामान गुंटूर मिर्ची यार्ड भेजना है",
      narrow_road: "पेदाकाकानी कच्ची सड़क से विजयवाड़ा के लिए बड़े आयशर 14ft ट्रक में 800 किलो भेजना है",
    },
  },
};

function t(key) {
  return (I18N[currentLang] && I18N[currentLang][key]) || I18N.en[key] || key;
}

function setLanguage(lang, btn) {
  currentLang = lang;
  document.documentElement.lang = lang;
  document.querySelectorAll(".lang-btn").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  applyTranslations();
}

function applyTranslations() {
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (I18N[currentLang][key]) {
      el.textContent = I18N[currentLang][key];
    }
  });
  document.getElementById("plainMessage").value = I18N[currentLang].notes[selectedScenario];
  renderRouteResults();
  renderTrackingState();
  loadTechSummary();
}

function initMap() {
  if (!map) {
    map = L.map("simpleMap").setView([16.38, 80.55], 10);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: "&copy; OpenStreetMap",
    }).addTo(map);
    mapLayer = L.layerGroup().addTo(map);
  }
  map.invalidateSize();
}

function setStepper(activeIdx) {
  for (let i = 1; i <= 4; i++) {
    const el = document.getElementById(`step-${i}`);
    el.classList.remove("active", "done");
    if (i < activeIdx) el.classList.add("done");
    else if (i === activeIdx) el.classList.add("active");
  }
}

function selectScenario(kind, btn) {
  selectedScenario = kind;
  document.querySelectorAll(".pill-btn").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  document.getElementById("plainMessage").value = I18N[currentLang].notes[kind];
}

function drawStopsOnMap(stops) {
  initMap();
  mapLayer.clearLayers();
  if (!stops || stops.length === 0) return;

  const points = [];
  stops.forEach((st, i) => {
    const ll = [st.lat, st.lng];
    points.push(ll);
    L.circleMarker(ll, {
      radius: i === 0 ? 9 : 7,
      color: i === 0 ? "#2563eb" : "#16a34a",
      fillColor: i === 0 ? "#2563eb" : "#16a34a",
      fillOpacity: 0.9,
    })
      .bindPopup(`<b>${st.location_name}</b><br/>${st.stop_type === "depot_start" ? t("startWord") : st.stop_type}`)
      .addTo(mapLayer);
  });

  if (points.length > 1) {
    const line = L.polyline(points, { color: "#2563eb", weight: 4, opacity: 0.85 }).addTo(mapLayer);
    map.fitBounds(line.getBounds(), { padding: [30, 30] });
  }

  document.getElementById("stopsTimeline").innerHTML = stops
    .map(
      (s, i) => `
      <div class="stop-row">
        <div class="stop-dot">${i + 1}</div>
        <div class="stop-info">
          <strong>${s.location_name}</strong>
          <div class="stop-time">${s.stop_type === "depot_start" ? t("startWord") : s.stop_type.toUpperCase()} &bull; ${s.distance_from_prev_km} ${t("fromPrev")}</div>
        </div>
      </div>`
    )
    .join("");
}

function buildRequest(kind) {
  const baseVehicle = {
    vehicle_id: "VEH_01",
    transporter_id: "TR_RAJU_01",
    transporter_name: "Raju Rural Logistics",
    vehicle_type: "tata_ace",
    max_weight_kg: 1000,
    max_volume_cft: 120,
    width_meters: 1.65,
    height_meters: 2.0,
    fuel_type: "diesel",
    toll_inclusion_status: "excluded",
    depot_location: {
      location_id: "DEP_VJA",
      location_name: "Vijayawada Autonagar",
      village_or_panchayat: "Vijayawada",
      district: "NTR",
      state: "Andhra Pradesh",
      road_class: "nh",
    },
  };

  if (kind === "disambig") {
    return {
      reference_id: "SIMPLE_DISAMBIG",
      departure_time_iso: "2026-11-28T08:00:00+05:30",
      vehicle: baseVehicle,
      shipments: [
        {
          shipment_id: "SHP_DUP",
          pickup_location: { location_id: "LOC_DUP", village_or_panchayat: "Gollapudi", district: "", state: "Andhra Pradesh" },
          delivery_location: { location_id: "LOC_GNT", location_name: "Guntur Mirchi Yard", village_or_panchayat: "Guntur", district: "Guntur", road_class: "nh" },
          weight_kg: 200,
          volume_cft: 20,
          earliest_pickup_iso: "2026-11-28T08:00:00+05:30",
          latest_delivery_iso: "2026-11-28T16:00:00+05:30",
        },
      ],
    };
  }

  if (kind === "narrow_road") {
    return {
      reference_id: "SIMPLE_NARROW",
      departure_time_iso: "2026-11-28T08:00:00+05:30",
      vehicle: { ...baseVehicle, vehicle_type: "eicher_14ft", max_weight_kg: 5000, width_meters: 2.35 },
      shipments: [
        {
          shipment_id: "SHP_PDK",
          pickup_location: { location_id: "LOC_PDK", location_name: "Pedakakani Village", village_or_panchayat: "Pedakakani", district: "Guntur", road_class: "village_unpaved" },
          delivery_location: baseVehicle.depot_location,
          weight_kg: 800,
          volume_cft: 60,
          earliest_pickup_iso: "2026-11-28T08:00:00+05:30",
          latest_delivery_iso: "2026-11-28T18:00:00+05:30",
        },
      ],
    };
  }

  return {
    reference_id: "SIMPLE_VJA_GNT_TNL",
    departure_time_iso: "2026-11-28T07:00:00+05:30",
    vehicle: baseVehicle,
    shipments: [
      {
        shipment_id: "SHP_1",
        pickup_location: baseVehicle.depot_location,
        delivery_location: { location_id: "LOC_GNT", location_name: "Guntur Mirchi Yard", village_or_panchayat: "Guntur", district: "Guntur", road_class: "nh" },
        weight_kg: 400,
        volume_cft: 40,
        earliest_pickup_iso: "2026-11-28T07:00:00+05:30",
        latest_delivery_iso: "2026-11-28T13:00:00+05:30",
      },
      {
        shipment_id: "SHP_2",
        pickup_location: { location_id: "LOC_MGL", location_name: "Mangalagiri", village_or_panchayat: "Mangalagiri", district: "Guntur", road_class: "sh" },
        delivery_location: { location_id: "LOC_TNL", location_name: "Tenali Mandi", village_or_panchayat: "Tenali", district: "Guntur", road_class: "sh" },
        weight_kg: 350,
        volume_cft: 35,
        earliest_pickup_iso: "2026-11-28T07:30:00+05:30",
        latest_delivery_iso: "2026-11-28T15:00:00+05:30",
      },
    ],
  };
}

async function postJson(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

function renderRouteResults() {
  if (!currentRoute) return;
  const a4 = currentRoute;
  const notice = document.getElementById("friendlyNotice");
  const stats = document.getElementById("summaryStats");
  const summary = document.getElementById("plainSummary");
  const actions = document.getElementById("dispatchActionArea");

  if (a4.status === "disambiguation_required") {
    stats.classList.add("hidden");
    summary.classList.add("hidden");
    actions.classList.add("hidden");
    const d = a4.disambiguation_requests[0];
    notice.innerHTML = `<strong>${t("disambigTitle")}</strong> ${t("disambigDesc")} <strong>${d.query_text}</strong>:<br/>` +
      d.candidates.map((c) => `&bull; ${c.display_name}`).join("<br/>") +
      `<br/><br/>${t("disambigFoot")}`;
    notice.classList.remove("hidden");
    return;
  }

  if (a4.status === "infeasible") {
    stats.classList.add("hidden");
    summary.classList.add("hidden");
    actions.classList.add("hidden");
    notice.innerHTML = `<strong>${t("narrowTitle")}</strong><br/>${a4.infeasibility.exact_reason}<br/><br/><strong>${t("suggestedAlts")}</strong><br/>` +
      a4.infeasibility.alternatives.map((a) => `&bull; ${a.description}`).join("<br/>");
    notice.classList.remove("hidden");
    return;
  }

  if (!currentCost || !a4.recommended_route) return;
  notice.classList.add("hidden");
  const rec = a4.recommended_route;
  document.getElementById("statDist").textContent = `${rec.total_distance_km} km`;
  document.getElementById("statTime").textContent = `${Math.round(rec.estimated_total_minutes)} ${t("minsWord")}`;
  document.getElementById("statPrice").textContent = `₹${currentCost.selected_option.cost_breakdown.total_landed_cost_inr}`;
  stats.classList.remove("hidden");

  summary.innerHTML = `<strong>${t("transporterWord")}:</strong> ${currentCost.selected_option.transporter_name} (Tata Ace)<br/><strong>${t("routeNoteWord")}:</strong> ${t("routeNoteDesc")} <strong>₹${currentCost.estimated_savings_vs_baseline_inr}</strong>.`;
  summary.classList.remove("hidden");
  actions.classList.remove("hidden");
  drawStopsOnMap(rec.stops);
}

function renderTrackingState() {
  if (!lastTrackingMode) return;
  if (lastTrackingMode === "live") {
    document.getElementById("trackingStatusText").textContent = t("liveStatus");
    document.getElementById("trackingDetail").textContent = t("liveDetail")(
      lastTrackingCoords.lat,
      lastTrackingCoords.lng,
      lastTrackingCoords.speed
    );
  } else if (lastTrackingMode === "stale") {
    document.getElementById("trackingStatusText").textContent = t("staleStatus");
    document.getElementById("trackingDetail").textContent = t("staleDetail");
  }
}

async function findBestRoutes() {
  const btn = document.getElementById("btnFindRoutes");
  btn.textContent = t("btnFinding");
  btn.disabled = true;

  try {
    await postJson("/api/v1/agent/intake", {
      session_id: `UI_${Date.now()}`,
      client_request_id: `REQ_${Date.now()}`,
      business_id: "BUS_042",
      preferred_language: currentLang,
      input_mode: "text",
      raw_text: document.getElementById("plainMessage").value,
      timestamp_utc: new Date().toISOString(),
    });

    const a4 = await postJson("/agent4/optimize", buildRequest(selectedScenario));
    currentRoute = a4;
    currentCost = null;
    lastTrackingMode = null;

    document.getElementById("cardRouteResult").classList.remove("hidden");
    document.getElementById("cardTracking").classList.add("hidden");

    if (a4.status === "disambiguation_required" || a4.status === "infeasible") {
      setStepper(2);
      renderRouteResults();
      return;
    }

    currentCost = await postJson("/agent5/optimize", {
      reference_id: a4.reference_id,
      route_id: a4.route_id,
      target_budget_inr: 3000,
      baseline_separate_cost_inr: 3600,
      sla_deadline_minutes: 360,
      quotes: [
        { quote_id: "Q_RAJU", transporter_id: "TR_RAJU_01", transporter_name: "Raju Rural Logistics", vehicle_id: "VEH_01", vehicle_type: "tata_ace", quoted_base_price_inr: 1650, toll_inclusion_status: "excluded", loading_included: true, reliability_score: 0.92 },
      ],
      route_alternatives: a4.agent5_handoff.ranked_alternatives,
    });

    setStepper(3);
    renderRouteResults();
    loadTechSummary();
  } finally {
    btn.textContent = t("btnFind");
    btn.disabled = false;
  }
}

async function approveAndTrack() {
  if (!currentRoute || !currentCost) return;
  const chk = document.getElementById("chkEway").checked;
  currentDispatch = await postJson("/agent6/coordinate", {
    reference_id: currentRoute.reference_id,
    cargo_value_inr: 25000,
    eway_bill_number: chk ? "EWB_371009988776" : null,
    local_road_confirmed: chk,
    auto_dispatch: true,
    agent4_handoff: currentRoute.agent6_handoff,
    agent5_handoff: currentCost.agent6_handoff,
  });
  setStepper(4);
  document.getElementById("cardTracking").classList.remove("hidden");
  await simulatePing(16.5062, 80.6480, 35);
  loadTechSummary();
}

async function simulatePing(lat, lng, speed) {
  if (!currentRoute) return;
  await postJson("/agent7/telemetry", {
    route_id: currentRoute.route_id,
    vehicle_id: "VEH_01",
    lat,
    lng,
    speed_kmph: speed,
    timestamp_iso: "2026-11-28T07:05:00+05:30",
  });
  lastTrackingMode = "live";
  lastTrackingCoords = { lat, lng, speed };
  renderTrackingState();
  loadTechSummary();
}

async function simulateSignalLoss() {
  if (!currentRoute) return;
  await postJson(`/agent7/check-staleness/${currentRoute.route_id}`, {
    current_time_iso: "2026-11-28T07:20:00+05:30",
    stale_threshold_seconds: 300,
  });
  lastTrackingMode = "stale";
  renderTrackingState();
  loadTechSummary();
}

async function loadTechSummary() {
  try {
    const res = await fetch("/aiops/health");
    const h = await res.json();
    document.getElementById("systemStatusPill").textContent = h.database_connected ? t("sysReady") : t("sysCheckDb");
    document.getElementById("techHealthText").textContent =
      `Agents: ${h.agents_active.length}/7 | Routes: ${h.metrics.routes_persisted} | Cost Runs: ${h.metrics.cost_optimizations_persisted} | Dispatches: ${h.metrics.dispatch_orders_persisted} | Alerts: ${h.metrics.tracking_alerts_logged}`;
  } catch (e) {
    document.getElementById("systemStatusPill").textContent = t("sysOffline");
  }
}

function toggleTechDetails() {
  document.getElementById("techSummaryCard").classList.toggle("hidden");
}

window.addEventListener("load", () => {
  initMap();
  applyTranslations();
});
