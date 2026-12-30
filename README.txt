JHANSI AHMEDABAD ROAD LINES  -  LR SOFTWARE
SSG Softech Solution

LAPTOP PAR CHALANE KE STEPS (Windows)
1. Python 3.10 ya naya install karein (python.org) - "Add Python to PATH" zaroor tick karein.
2. ZIP ko extract karein.
3. run.bat par double-click karein. Pehli baar internet chahiye (2-5 minute).
   Notepad khulega: GEMINI_API_KEY daalkar save karein (voice ke liye).
4. Browser mein http://localhost:8501 khulega. Pehli baar apna password banayein.
5. "Shortcut to Desktop.bat" se desktop par icon ban jaata hai.

PEHLI BAAR YE CHECK KAREIN (Company Details page)
- Pehla LR No.: abhi 597 rakha hai. Book mein jo agla number ho wo daalein.
- Branch ke mobile: doosra number 9726129448 LR ki photo mein aadha dhaka tha, mila lein.
- Digital signature ki photo yahin se lagti hai.

NAYA LR
- Sirf LR No. aur Truck No. bharkar bhi LR save, PDF aur Print ho jaata hai (branch ko bhejne ke liye). Baaki baad mein Saved LR > Edit se bharein.
- Mic mein bolein, ya voice file daalein, ya haath se bharein. Consignor, Consignee, From, To aur Truck ke
  dropdown purane LR se bharte hain. Party ka address aur GSTIN ek baar daalne par yaad rehta hai.
- Truck No. daalte hi us gaadi ke Owner / Driver ka naam aur mobile pichhli LR se aa jaata hai.
- Weight mein unit likhein: 25 MT, 500 KG, 40 quintal ya Fixed. Charged weight alag ho to alag likhein;
  Freight = Charged weight x Rate (Charged khaali ho to Actual x Rate).
- LR ka Total = Freight + Labour Charge - Advance. Yahi rakam neeche "To Pay Rs." mein chhapti hai.
  Paid ho to wahan "PAID", TBB ho to "TBB" chhapta hai.
- Advance ki rakam "gaadi walon ke ru... advance" wali Hindi line mein bhi apne aap chhapti hai.
- Reports aur Bill mein "Freight + Labour" advance kaatne se pehle ki rakam hai.

TRUCK REPORT
- Menu > Truck Report. Truck number chunein: us gaadi mein lade saare LR dikhenge. PDF, Excel aur Print teeno hain.
- Driver ko deni ho to "Bhada / amount" ka tick hata dein.

PARTY LEDGER
- Menu > Party Ledger: Consignor, Consignee ya bill wali party chunein, phir Daily / Weekly / Monthly / Apni dates. PDF, Excel, Print.
- "WhatsApp Web par bhejein": message ke saath link jaata hai, party usse PDF aur Excel download karti hai (90 din). Laptop version mein file download hoti hai, WhatsApp mein khud lagani hoti hai.
- Party ka WhatsApp number ek baar daalein (yahan ya Parties page par), phir yaad rehta hai.
- Party ka payment aur purana bakaya Kharcha / Payment page par likhein. Ledger aur Hisab Reports > Party Payment ka baaki hamesha ek hi rehta hai.

HISAB (kharcha, profit, EMI)
- Sabse pehle Menu > Meri Gaadiyan / EMI: apni saari gaadiyon ke number ek saath jodein. Loan ho to EMI, kul kist, pehli EMI ki date aur pehle bhari kist bharein.
- Kharcha / Payment: gaadi aur trip chunkar Diesel, Toll, Salary, EMI waghera ek saath bharein. Party ka payment aur driver ka advance bhi yahin likhein.
- Driver ko diya advance khud kharcha nahi hai. Driver hisab de to kharcha "Driver ne, apne advance se" chunkar likhein. Baaki = advance - kharcha - salary - lautaya.
- Trip = ek gaadi ki ek din ki saari LR. Kamai = Freight + Labour (bill bana ho to bill ki rakam). Net Profit = Kamai - Kharcha.
- Dashboard: sabhi gaadiyan ek saath. Hisab Reports: Truck Wise, Monthly Profit & Loss, Trip Wise, Party Payment, Driver Advance, EMI / Loan (PDF, Excel, Print).
- Backup ki Excel aur JSON dono mein ye saara hisab aata hai.

LETTERHEAD
- Menu > Letterhead: Ref, Date, Kisko, Subject aur matter type karein (Hindi / English), phir PDF ya Print. Lamba letter agle page par bhi letterhead par aata hai.
- Shabd mota karna ho to **shabd** likhein. Saved letter baad mein kholkar badal sakte hain, ya "Copy se naya" banayein.
- letterhead.jpg file app.py ke saath rehni chahiye.

BAAKI
- Saved LR / Saved Bills: list mein line par click karein, phir Edit, PDF ya Print.
- Delete: Saved LR / Saved Bills mein chunkar neeche "delete karein" kholein, tick karein, phir Delete. Bill mein juda LR
  tabhi hatega jab pehle uska bill delete ho.
- Bill: ek ya kai LR ka ek bill. "GST (RCM 5%)" chunein to tax table chhapti hai (total mein nahi judta), "Non GST" mein tax nahi chhapta.
  Party ka GST / Non GST Parties page par ek baar set karein, bill mein apne aap aayega. TDS / documents wala section nahi hai.
- Parties, LR Register (Excel), Reports (Day-wise, Month-wise, LR Details Excel), Password.
- Backup: menu > Backup se poora data ek file mein lein, aur usi se wapas (Restore) karein. Hafte mein ek baar zaroor lein.

ONLINE CHALANA HO (Streamlit Cloud)
- Folder ki saari files GitHub par daalein (.github folder aur logo.png bhi). secrets.toml aur lr.db kabhi nahi.
- LR surakshit rakhne ke liye SUPABASE_SETUP.txt karein. Table ka naam: lr_jhansi
- App ka naam jhansi-ahmedabad-road-lines rakhein; alag naam ho to keep_awake.py mein link badlein.
- QR se LR kholne ke liye Company Details mein "App ka online link" bharein.
- Online mein signature.png GitHub par hi daalein; app se upload ki photo restart par hat jaati hai.
