// Desk file models/DsoX2014AScope.sysml (own file, owner decision on od11). Staged as proposal fra-v09-dso-scope, not saved.
// Sources (page = printed page):
//   [DS] Keysight 5990-6618EN data sheet, 2000 X-Series
//        https://www.keysight.com/content/dam/keysight/en/doc/ungate/data-sheets/5990-6618.pdf
//   [UG] Keysight 2000 X-Series User's Guide 75015-97137
//        https://www.keysight.com/content/dam/keysight/en/doc/gate/user-manuals/9018-03426.pdf
//   [PG] Keysight 2000 X-Series Programmer's Guide 9018-06893 v02.66
//        https://www.keysight.com/content/dam/keysight/en/doc/gate/programming-guides/9018-06893.pdf
// Generic: no addresses, serials, hostnames or lab data.

package DsoX2014AScope {
    private import ScalarValues::*;
    private import ISQ::*;
    private import SI::*;

    doc /* Keysight InfiniiVision DSO-X 2014A oscilloscope as driven by the FRA app over a
         * LAN raw socket. Limits are constraints with a SourceRef; anything a source does
         * not state is an OpenDecision. */

    // ---------- provenance and open decisions ----------
    metadata def SourceRef {
        attribute pointer : String;     // document key + printed page, e.g. "PG p.744"
        attribute confirmed : Boolean;  // false = inferred or UNCONFIRMED
    }
    metadata def OpenDecision {
        attribute decider : String;
        attribute question : String;
    }

    // ---------- enumerations (no reserved words) ----------
    enum def CouplingKind { acCoupled; dcCoupled; }                 // PG p.242; AC = 10 Hz HPF UG p.64
    enum def AcquireType { normalType; averageType; highRes; peakDetect; }   // PG p.215
    enum def PointsMode { normalRecord; maximumRecord; rawRecord; }  // PG p.742
    enum def WaveFormat { byteFormat; wordFormat; asciiFormat; }     // PG p.739
    enum def SweepKind { autoSweep; normalSweep; }                   // PG p.664
    enum def WgenLoad { highZ; fiftyOhm; }                           // PG p.786 ONEMeg|FIFTy
    enum def WgenShape { sine; square; ramp; pulse; noise; dcLevel; } // PG p.767
    enum def EdgeSlope { positive; negative; either; alternating; }  // PG p.681
    enum def ScpiReplyForm { noReply; textLine; numberLine; definiteBlock; }
    enum def SampleCode {
        doc /* BYTE data special codes, PG p.737 */
        hole;          // 0x00: no data at this point
        clippedLow;    // 0x01
        clippedHigh;   // 0xFF
    }

    // ---------- SCPI command items ----------
    item def ScpiCommandItem {
        attribute header : String;
        attribute replyForm : ScpiReplyForm;
        attribute guideRef : String;
    }
    package ScpiCommands {
        doc /* Spellings as used in src/fra/contracts SCPI_TABLE plus the ones the table lacks
             * (marked missing). Each has its PG page; this is what flips sim_defined=False. */
        item identify : ScpiCommandItem { :>> header = "*IDN?"; :>> replyForm = ScpiReplyForm::textLine; :>> guideRef = "PG p.147"; }
        item resetAll : ScpiCommandItem { :>> header = "*RST"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.153"; }
        item clearStatus : ScpiCommandItem { :>> header = "*CLS"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.142"; }
        item opcQuery : ScpiCommandItem { :>> header = "*OPC?"; :>> replyForm = ScpiReplyForm::numberLine; :>> guideRef = "PG p.149"; }
        item esrQuery : ScpiCommandItem { :>> header = "*ESR?"; :>> replyForm = ScpiReplyForm::numberLine; :>> guideRef = "PG p.145 (missing in table)"; }
        item errorQuery : ScpiCommandItem { :>> header = ":SYSTem:ERRor?"; :>> replyForm = ScpiReplyForm::textLine; :>> guideRef = "PG p.624"; }
        item operCondition : ScpiCommandItem { :>> header = ":OPERegister:CONDition?"; :>> replyForm = ScpiReplyForm::numberLine; :>> guideRef = "PG p.185 (missing in table)"; }
        item triggerSeen : ScpiCommandItem { :>> header = ":TER?"; :>> replyForm = ScpiReplyForm::numberLine; :>> guideRef = "PG p.200 (missing in table)"; }
        item wgenShape : ScpiCommandItem { :>> header = ":WGEN:FUNCtion"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.767"; }
        item wgenFrequency : ScpiCommandItem { :>> header = ":WGEN:FREQuency"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.766"; }
        item wgenAmplitude : ScpiCommandItem { :>> header = ":WGEN:VOLTage"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.789"; }
        item wgenOffset : ScpiCommandItem { :>> header = ":WGEN:VOLTage:OFFSet"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.792"; }
        item wgenLoad : ScpiCommandItem { :>> header = ":WGEN:OUTPut:LOAD"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.786"; }
        item wgenOutput : ScpiCommandItem { :>> header = ":WGEN:OUTPut"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.785"; }
        item chanProbe : ScpiCommandItem { :>> header = ":CHANnel<n>:PROBe"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.248"; }
        item chanScale : ScpiCommandItem { :>> header = ":CHANnel<n>:SCALe"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.255"; }
        item chanCoupling : ScpiCommandItem { :>> header = ":CHANnel<n>:COUPling"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.242"; }
        item chanOffset : ScpiCommandItem { :>> header = ":CHANnel<n>:OFFSet"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.247"; }
        item chanDisplay : ScpiCommandItem { :>> header = ":CHANnel<n>:DISPlay"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.243 (missing in table)"; }
        item chanBwLimit : ScpiCommandItem { :>> header = ":CHANnel<n>:BWLimit"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.241 (missing in table)"; }
        item timebaseScale : ScpiCommandItem { :>> header = ":TIMebase:SCALe"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.647"; }
        item acqType : ScpiCommandItem { :>> header = ":ACQuire:TYPE"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.215 (missing in table)"; }
        item acqCount : ScpiCommandItem { :>> header = ":ACQuire:COUNt"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.206 (missing in table)"; }
        item sampleRateQuery : ScpiCommandItem { :>> header = ":ACQuire:SRATe?"; :>> replyForm = ScpiReplyForm::numberLine; :>> guideRef = "PG p.214"; }
        item memoryDepthQuery : ScpiCommandItem { :>> header = ":ACQuire:POINts?"; :>> replyForm = ScpiReplyForm::numberLine; :>> guideRef = "PG p.208"; }
        item runCmd : ScpiCommandItem { :>> header = ":RUN"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.195"; }
        item stopCmd : ScpiCommandItem { :>> header = ":STOP"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.199"; }
        item singleCmd : ScpiCommandItem { :>> header = ":SINGle"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.197"; }
        item digitizeCmd : ScpiCommandItem { :>> header = ":DIGitize"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.177"; }
        item trigMode : ScpiCommandItem { :>> header = ":TRIGger:MODE"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.662"; }
        item trigSweep : ScpiCommandItem { :>> header = ":TRIGger:SWEep"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.664 (missing in table)"; }
        item trigSource : ScpiCommandItem { :>> header = ":TRIGger:EDGE:SOURce"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.682"; }
        item trigLevel : ScpiCommandItem { :>> header = ":TRIGger:EDGE:LEVel"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.679"; }
        item trigSlope : ScpiCommandItem { :>> header = ":TRIGger:EDGE:SLOPe"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.681 (missing in table)"; }
        item wavSource : ScpiCommandItem { :>> header = ":WAVeform:SOURce"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.749"; }
        item wavFormat : ScpiCommandItem { :>> header = ":WAVeform:FORMat"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.739"; }
        item wavUnsigned : ScpiCommandItem { :>> header = ":WAVeform:UNSigned"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.755"; }
        item wavPointsMode : ScpiCommandItem { :>> header = ":WAVeform:POINts:MODE"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.742"; }
        item wavPoints : ScpiCommandItem { :>> header = ":WAVeform:POINts"; :>> replyForm = ScpiReplyForm::noReply; :>> guideRef = "PG p.740"; }
        item wavPreamble : ScpiCommandItem { :>> header = ":WAVeform:PREamble?"; :>> replyForm = ScpiReplyForm::textLine; :>> guideRef = "PG p.744"; }
        item wavData : ScpiCommandItem { :>> header = ":WAVeform:DATA?"; :>> replyForm = ScpiReplyForm::definiteBlock; :>> guideRef = "PG p.737"; }
    }

    // ---------- waveform preamble ----------
    item def Preamble {
        doc /* :WAVeform:PREamble? fields in reply order, PG p.744. */
        attribute formatCode : Integer;     // 0 BYTE, 1 WORD, 4 ASCii
        attribute typeCode : Integer;       // 0 NORM, 1 PEAK, 2 AVER (PG p.744; p.728 says 3 AVER, 4 HRES)
        attribute pointCount : Integer;
        attribute averageCount : Integer;
        attribute xIncrement : TimeValue;   // sample spacing of the transferred record
        attribute xOrigin : TimeValue;      // time of first point
        attribute xReference : Integer;     // 0, PG p.729
        attribute yIncrement : ElectricPotentialValue;
        attribute yOrigin : ElectricPotentialValue;  // voltage at centre screen, PG p.745
        attribute yReference : Integer;     // code at centre screen, PG p.762; 128 for BYTE inferred from p.744
        assert constraint byteRefNote { formatCode == 0 implies (yReference >= 0 and yReference <= 255) }
    }
    calc def CodeToVolts {
        doc /* V = (code - yReference) * yIncrement + yOrigin, PG p.731-732 */
        in code : Integer;
        in pre : Preamble;
        return v : ElectricPotentialValue = pre.yIncrement * (code - pre.yReference) + pre.yOrigin;
    }

    // ---------- signals for the acquisition state machine ----------
    item def DigitizeSignal;
    item def RunSignal;
    item def StopSignal;
    item def SingleSignal;
    item def TriggerSignal;
    item def RecordCompleteSignal;
    item def DeviceClearSignal;

    // ---------- ports ----------
    port def ScpiSocketPort {
        doc /* LXI raw socket on the DSOXLAN module. PG p.67, p.133. */
        attribute socketPort : Integer = 5025;
        attribute telnetPort : Integer = 5024;   // prompt; not for binary data, PG p.737
        attribute terminator : String = "LF";
    }
    port def ProbeInputPort {
        attribute inputResistance : ResistanceValue = 1000000 [ohm];   // DS p.22, +-2 %
        attribute inputCapacitance : CapacitanceValue = 11e-12 [F];    // DS p.22
    }
    port def GenOutputPort {
        attribute sourceResistance : ResistanceValue = 50 [ohm];       // PG p.786; fixed
    }

    // ---------- sub-parts ----------
    part def AnalogChannel {
        @SourceRef { :>> pointer = "DS p.22; PG p.241-255"; :>> confirmed = true; }
        attribute channelNumber : Integer;
        attribute voltsPerDiv : ElectricPotentialValue;
        attribute offset : ElectricPotentialValue;
        attribute coupling : CouplingKind;
        attribute probeRatio : Real;
        attribute bwLimitOn : Boolean;
        attribute adcBits : Integer = 8;                                // DS p.22
        attribute verticalDivisions : Integer = 8;                      // PG p.254 range = 8 x scale
        attribute codesPerDiv : Integer = 32;                           // inferred 256 / 8
        attribute bwLimitFreq : FrequencyValue = 20000000 [Hz];         // DS/UG; PG p.241 says ~25 MHz (od12)
        port probeIn : ProbeInputPort;
        assert constraint scaleRange { voltsPerDiv >= 0.001 [V] and voltsPerDiv <= 5 [V] }   // at probe 1:1
        assert constraint offsetRange {
            doc /* DS p.22; out-of-range offset clamps silently, PG p.247 */
            (voltsPerDiv <= 0.2 [V] implies (offset >= -2 [V] and offset <= 2 [V])) and
            (voltsPerDiv > 0.2 [V] implies (offset >= -50 [V] and offset <= 50 [V]))
        }
        assert constraint probeRange { probeRatio >= 0.001 and probeRatio <= 10000 }  // PG p.248
        // FRA usage should redefine coupling = dcCoupled: AC is a 10 Hz high-pass (UG p.64)
        // and WaveGen reaches 0.1 Hz. Kept out of the generic def so AC stays possible.
    }

    part def WaveGenUnit {
        @SourceRef { :>> pointer = "DS p.26 (typical); PG p.765-792; UG p.245-255"; :>> confirmed = true; }
        doc /* Option DSOX2WAVEGEN. Output off at power-on and after *RST; overload switches it off in ~10 ms. */
        attribute shape : WgenShape;
        attribute frequency : FrequencyValue;
        attribute amplitudePp : ElectricPotentialValue;
        attribute dcOffset : ElectricPotentialValue;
        attribute load : WgenLoad;
        attribute outputOn : Boolean;
        attribute freqResolution : FrequencyValue = 0.1 [Hz];   // or 4 digits, larger of the two
        port genOut : GenOutputPort;
        assert constraint sineRange { shape == WgenShape::sine implies (frequency >= 0.1 [Hz] and frequency <= 20000000 [Hz]) }
        assert constraint amplitudeRange {
            (load == WgenLoad::fiftyOhm implies (amplitudePp >= 0.01 [V] and amplitudePp <= 2.5 [V])) and
            (load == WgenLoad::highZ implies (amplitudePp >= 0.02 [V] and amplitudePp <= 5 [V]))
        }
        assert constraint offsetRange {
            doc /* DS p.26. Joint limit with amplitude is UNCONFIRMED (od13). */
            (load == WgenLoad::fiftyOhm implies (dcOffset >= -1.25 [V] and dcOffset <= 1.25 [V])) and
            (load == WgenLoad::highZ implies (dcOffset >= -2.5 [V] and dcOffset <= 2.5 [V]))
        }
    }

    part def Timebase {
        @SourceRef { :>> pointer = "DS p.22; PG p.645-647"; :>> confirmed = true; }
        attribute secondsPerDiv : TimeValue;
        attribute horizontalDivisions : Integer = 10;
        assert constraint scaleRange { secondsPerDiv >= 5e-9 [s] and secondsPerDiv <= 50 [s] }
    }

    part def Acquisition {
        @SourceRef { :>> pointer = "DS p.22-23, p.29; PG p.206-215, p.727-745"; :>> confirmed = true; }
        attribute acqType : AcquireType;
        attribute averageCount : Integer;
        attribute pointsMode : PointsMode;
        attribute transferPoints : Integer;
        attribute transferFormat : WaveFormat;
        attribute memoryDepthPerChannel : Integer;   // 1 000 000 (post-2018 / DSOX2PLUS1) or 100 000: od01
        attribute sampleRateInterleaved : FrequencyValue = 2e9 [Hz];  // Sa/s, half the channels (DS p.22)
        attribute sampleRatePerChannel : FrequencyValue = 1e9 [Hz];   // Sa/s, all channels (DS p.22)
        attribute measurementRecordMax : Integer = 62500;  // PG p.742
        assert constraint countRange { averageCount >= 2 and averageCount <= 65536 }   // PG p.206
        assert constraint normalPoints {
            pointsMode == PointsMode::normalRecord implies
                (transferPoints == 100 or transferPoints == 250 or transferPoints == 500 or transferPoints == 1000)   // PG p.740
        }
        assert constraint averagePoints { acqType == AcquireType::averageType implies transferPoints <= 1000 }  // PG p.731
        assert constraint rawNeedsNormalOrHres {
            pointsMode == PointsMode::rawRecord implies
                (acqType == AcquireType::normalType or acqType == AcquireType::highRes)   // PG p.731
        }

        state def AcquisitionStates {
            doc /* Run state seen through :OPERegister:CONDition? bit 3 (Run, value 8), PG p.185.
                 * :DIGitize blocks later queries until recordReady (PG p.885); only a device clear
                 * stops it (PG p.177). */
            entry; then stopped;
            state stopped;
            state running;
            state singleArmed;      // :SINGle, waiting for one trigger
            state digitizing;       // :DIGitize, waiting for trigger and the full average count
            transition stopped_run first stopped accept RunSignal then running;
            transition stopped_single first stopped accept SingleSignal then singleArmed;
            transition stopped_digitize first stopped accept DigitizeSignal then digitizing;
            transition running_stop first running accept StopSignal then stopped;
            transition running_digitize first running accept DigitizeSignal then digitizing;
            transition armed_trig first singleArmed accept TriggerSignal then stopped;
            transition armed_stop first singleArmed accept StopSignal then stopped;
            transition digitize_complete first digitizing accept RecordCompleteSignal then stopped;
            transition digitize_clear first digitizing accept DeviceClearSignal then stopped;
        }
    }

    part def EdgeTriggerUnit {
        @SourceRef { :>> pointer = "PG p.662-682"; :>> confirmed = true; }
        attribute sweep : SweepKind;           // *RST = autoSweep
        attribute sourceChannel : Integer;     // CHANnel<n>; EXTernal, LINE, WGEN also allowed
        attribute level : ElectricPotentialValue;  // within +-0.75 x full scale of centre
        attribute slope : EdgeSlope;
    }

    part def StatusReporting {
        @SourceRef { :>> pointer = "PG p.142-149, p.185, p.411, p.624, p.874"; :>> confirmed = true; }
        attribute errorQueueDepth : Integer = 30;     // FIFO; overflow -> 350 "Queue overflow"
        attribute emptyErrorReply : String = "+0,\"No error\"";
        attribute runBitMask : Integer = 8;           // :OPERegister:CONDition? bit 3
        attribute waitTrigBitMask : Integer = 32;     // bit 5
    }

    part def LanModule {
        @SourceRef { :>> pointer = "UG p.42, p.275-276; DS p.13, p.27; PG p.67"; :>> confirmed = true; }
        doc /* Option DSOXLAN. LAN is not built in; one plug-in module at a time.
             * Concurrent connections, second-connection and abrupt-disconnect behaviour,
             * idle timeout and device clear over a raw socket are UNCONFIRMED (od07). */
        port scpi : ScpiSocketPort;
    }

    // ---------- the instrument ----------
    part def DsoX2014A {
        @SourceRef { :>> pointer = "DS p.21-22; PG p.147"; :>> confirmed = true; }
        doc /* 4 analog channels, 100 MHz, 2 GSa/s interleaved / 1 GSa/s per channel.
             * *IDN? = "<vendor>,DSO-X 2014A,<serial>,<firmware>"; PG p.147 shows
             * AGILENT TECHNOLOGIES; newer firmware vendor string UNCONFIRMED (od08). */
        attribute bandwidth : FrequencyValue = 100000000 [Hz];
        attribute analogChannelCount : Integer = 4;
        attribute firmwareRevision : String;   // 4th field of *IDN?; record on the unit

        part channel : AnalogChannel [4];
        part waveGen : WaveGenUnit;
        part timebase : Timebase;
        part acquisition : Acquisition;
        part edgeTrigger : EdgeTriggerUnit;
        part statusRegs : StatusReporting;
        part lanModule : LanModule;

        port lan : ScpiSocketPort;   // relay of the module port
        bind lan = lanModule.scpi;
        port genOut : GenOutputPort;
        bind genOut = waveGen.genOut;

        exhibit state acqState : Acquisition::AcquisitionStates;
    }

    // ---------- status and sync sequences ----------
    action def LinkOpenSequence {
        doc /* Owner decision (clear at link open), part 1: *CLS at link open. *CLS empties the
             * 30-deep error queue (PG p.142), so later :SYSTem:ERRor? reads report this
             * session only. Then *IDN? to check model. Then the probe hold (FRA-ACQ-13, owner decision
             * 2026-12-24): chanProbe = 1 on both channels in use, so the probe ratio is applied
             * once, in software (FRA-ACQ-10). The same step is repeated after any reset (*RST,
             * ResetRequested, reconnect), before the first acquisition. */
        action sendClear;     // *CLS
        action readIdentity;  // *IDN?
        action holdProbeRatio;  // :CHANnel<n>:PROBe 1 per channel in use (chanProbe = 1)
        first sendClear then readIdentity;
        first readIdentity then holdProbeRatio;
    }
    action def SafeOffSequence {
        doc /* Owner decision (error read after safe-off), part 2: keep the error-queue read after safe-off.
             * :WGEN:OUTPut 0, then *OPC? (PG p.149), then read :SYSTem:ERRor? until +0
             * (at most 30 entries + 1), so a refused off command is seen (FRA-SAFE-*, FRA-CHK-12). */
        action outputOff;     // :WGEN:OUTPut 0
        action waitComplete;  // *OPC? -> 1
        action drainErrors;   // :SYSTem:ERRor? until code 0
        first outputOff then waitComplete;
        first waitComplete then drainErrors;
    }
    action def AcquirePointSequence {
        doc /* One FRA point, proposed (PG Ch 36 p.884-891). Pattern choice is od05. */
        action setFrequency;    // :WGEN:FREQuency f; read back :WGEN:FREQuency? (FRA-STIM-08)
        action settle;          // *OPC? then settle time (od06, FRA-SWP-04)
        action setTimebase;     // :TIMebase:SCALe
        action acquire;         // :DIGitize CHAN<a>,CHAN<b> (blocking) or :SINGle + poll OPER bit 3
        action transfer;        // per channel: SOURce, PREamble?, DATA? (BYTE block)
        first setFrequency then settle;
        first settle then setTimebase;
        first setTimebase then acquire;
        first acquire then transfer;
    }

    // ---------- connection to FraModel (comment only; not a model change) ----------
    comment FraConnection
    /* Proposed links on the desk (od11 decided: own file; the specialise-or-replace choice is open):
     *   FraModel InstrumentLink lan port  -> DsoX2014A::lan (raw socket 5025)
     *   DsoX2014A::waveGen.genOut          -> DUT input (and inTap -> channel[1].probeIn)
     *   DUT outTap                         -> channel[2].probeIn
     *   FraModel::Hardware::DsoX2014A either specialises DsoX2014AScope::DsoX2014A or is replaced by it.
     *   WaveGenControl.scpiContract and ScopeAcquisition.scpiContract reference ScpiCommands.
     */

    // ---------- open decisions ----------
    package OpenDecisions {
        part od01 { @OpenDecision { :>> decider = "owner"; :>> question = "Memory depth of the unit: 100 kpts or 1 Mpts? Measure :ACQuire:POINts? and :WAV:POIN? MAX."; } }
        part od02 { @OpenDecision { :>> decider = "owner"; :>> question = "Points mode: NORMal (<=1000) or RAW (stopped, MAIN, NORMal/HRES)?"; } }
        part od03 { @OpenDecision { :>> decider = "owner"; :>> question = "Averaging on PC (N x :DIGitize) or on scope (:ACQuire:TYPE AVER, WORD, <=1000 points)?"; } }
        part od04 { @OpenDecision { :>> decider = "owner"; :>> question = "Trigger source (CH1 or WGEN), level, slope and sweep (AUTO never hangs; NORMal for stable phase)?"; } }
        part od05 { @OpenDecision { :>> decider = "owner"; :>> question = "Wait pattern: blocking :DIGitize with timeout >= acquisition time, or :SINGle + poll :OPERegister:CONDition? bit 3?"; } }
        part od06 { @OpenDecision { :>> decider = "bench"; :>> question = "WaveGen settling after a frequency change, before acquisition (not in any source)."; } }
        part od07 { @OpenDecision { :>> decider = "bench"; :>> question = "Second socket connection, idle timeout, abrupt disconnect during :DIGitize, device clear over raw socket."; } }
        part od08 { @OpenDecision { :>> decider = "owner"; :>> question = "Accepted *IDN? vendor strings (AGILENT and/or KEYSIGHT TECHNOLOGIES); record firmware."; } }
        part od09 { @OpenDecision { :>> decider = "owner"; :>> question = "DECIDED (owner decision 2026-12-24): clip = byte 1 or 255 (WORD 0x0100 or 0xFF00), exact codes only, no margin guard; hole = byte 0 (WORD 0x0000): bench tool point error with reason hole, app acquisitionFailed with the existing retry. The scope is set to :ACQuire:TYPE NORMal and :WAVeform:UNSigned ON, with no scope averaging. Carried by FRA-CHK-10, FRA-CHK-11, FRA-ACQ-05, FRA-ACQ-06 and FRA-ACQ-12."; } }
        part od10 { @OpenDecision { :>> decider = "owner"; :>> question = "FRA-ACQ-09 sample rate from preamble xIncrement instead of :ACQuire:SRATe??"; } }
        part od11 { @OpenDecision { :>> decider = "owner"; :>> question = "DECIDED: scope package is its own desk file. Still open: FraModel::Hardware::DsoX2014A specialises DsoX2014AScope::DsoX2014A or is replaced by it (FraModel not edited here)."; } }
        part od12 { @OpenDecision { :>> decider = "owner"; :>> question = "BW limit 20 MHz (DS/UG) or ~25 MHz (PG p.241) in the model?"; } }
        part od13 { @OpenDecision { :>> decider = "bench"; :>> question = "Joint WaveGen amplitude/2 + |offset| limit per load (not stated)."; } }
    }
}
