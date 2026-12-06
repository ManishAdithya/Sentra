# Sentra — Complete System Flowchart

Start at **Launch Sentra** and follow the arrows. This is a conceptual workflow based on the previously discussed architecture; exact transitions and failure policies have not been reverified against the latest source.

```mermaid
flowchart TD
 A([START: Launch Sentra]) --> B[Initialize desktop UI and load configuration]
 B --> C{Registered profile exists?}
 C -->|No| D[Create user profile and set PIN]
 D --> E[Initialize webcam]
 E --> F[Capture live video frames]
 F --> G[Detect facial landmarks]
 G --> H{Valid periocular region?}
 H -->|No| F
 H -->|Yes| I[Crop and normalize eye region]
 I --> J[Extract biometric features]
 J --> K{Enough valid samples collected?}
 K -->|No| F
 K -->|Yes| L[Aggregate biometric features]
 L --> M[Generate transformation using PIN and salt]
 M --> N[Generate BioHash template]
 N --> O[Store protected biometric profile locally]
 O --> P[Select registered profile]
 C -->|Yes| P
 P --> Q[Enter PIN]
 Q --> R{PIN verification successful?}
 R -->|No| Q
 R -->|Yes| S[Initialize authentication camera]
 S --> T[Capture periocular region]
 T --> U[Extract live biometric features]
 U --> V[Apply user-specific BioHash transformation]
 V --> W[Compare against enrolled template]
 W --> X{Biometric identity matches?}
 X -->|No| Y[Reject authentication]
 Y --> Q
 X -->|Yes| Z[Initiate blink-based liveness challenge]
 Z --> AA[Track eye landmarks and eye closure]
 AA --> AB{Valid blink detected within time limit?}
 AB -->|No| Y
 AB -->|Yes| AC[Authentication successful]
 AC --> AD[Activate Sentra Guarding Engine]
 AD --> AE[Initialize monitoring thread, buffers and timers]
 AE --> AF[Capture webcam frame]
 AF --> AG{Camera frame available?}
 AG -->|No| AH[Handle camera failure]
 AH --> AI[Apply camera failure security policy]
 AI --> AJ{Lock required?}
 AJ -->|Yes| LOCK
 AJ -->|No: Retry| AF
 AG -->|Yes| AK[Detect faces and facial landmarks]
 AK --> AL{Any face detected?}
 AL -->|No| AM[Start or update absence timer]
 AM --> AN{Absence exceeds allowed duration?}
 AN -->|Yes| LOCK
 AN -->|No| LOOP
 AL -->|Yes| AO[Locate periocular regions]
 AO --> AP{Usable biometric samples?}
 AP -->|No| AQ[Handle occlusion or poor frame quality]
 AQ --> AR{Grace period exceeded?}
 AR -->|Yes| LOCK
 AR -->|No| LOOP
 AP -->|Yes| AS[Crop and preprocess periocular regions]
 AS --> AT[Extract biometric embeddings]
 AT --> AU[Update sliding-window feature buffer]
 AU --> AV[Aggregate recent biometric features]
 AV --> AW[Apply BioHash transformation]
 AW --> AX[Compare with registered owner template]
 AX --> AY[Calculate and smooth similarity scores]
 AY --> AZ{Identity classification}
 AZ -->|High similarity| BA[Authorized owner recognized]
 AZ -->|Intermediate similarity| BB[Uncertain identity]
 AZ -->|Low similarity| BC[Unauthorized identity detected]
 BB --> BD[Start or update uncertainty timer]
 BD --> BE{Uncertainty persists beyond grace period?}
 BE -->|Yes| LOCK
 BE -->|No| LOOP
 BC --> BF[Start or update unauthorized presence timer]
 BF --> BG{Unauthorized presence confirmed?}
 BG -->|Yes| LOCK
 BG -->|No| LOOP
 BA --> BH[Reset applicable absence and identity timers]
 BH --> BI{Additional person detected?}
 BI -->|Yes| BJ[Evaluate onlooker protection policy]
 BJ --> BK[Activate privacy shield if required]
 BK --> LOOP
 BI -->|No| BL[Deactivate privacy shield if active]
 BL --> BM[Allow normal workstation access]
 BM --> LOOP
 LOOP{Guarding still enabled?}
 LOOP -->|Yes| AF
 LOOP -->|No| STOP[Stop monitoring and release webcam]
 STOP --> END([Return to Sentra dashboard])
 LOCK[Security threat confirmed] --> CA[Request native Windows workstation lock]
 CA --> CB[Windows lock screen activated]
 CB --> CC[Release webcam and suspend monitoring]
 CC --> CD[Wait for Windows session unlock]
 CD --> CE{Windows authentication successful?}
 CE -->|No| CD
 CE -->|Yes| CF[Resume Sentra guarding]
 CF --> AE
 classDef decision fill:#fff4cc,stroke:#ca8a04,color:#222
 classDef safe fill:#dcfce7,stroke:#16a34a,color:#222
 classDef danger fill:#fee2e2,stroke:#dc2626,color:#222
 classDef biometric fill:#ede9fe,stroke:#8b5cf6,color:#222
 classDef privacy fill:#ffedd5,stroke:#f97316,color:#222
 class C,H,K,R,X,AB,AG,AJ,AL,AN,AP,AR,AZ,BE,BG,BI,LOOP,CE decision
 class A,AC,BA,BH,BL,BM,CF safe
 class Y,BC,LOCK,CA,CB danger
 class G,I,J,L,M,N,T,U,V,W,Z,AA,AO,AS,AT,AU,AV,AW,AX,AY biometric
 class AM,AQ,BB,BD,BF,BJ,BK,AH,AI privacy
```

**Legend:** Green — authorized access/start; red — threat and locking; purple — biometric processing; yellow — decisions; orange — protective handling.
