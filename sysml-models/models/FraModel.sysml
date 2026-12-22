package FraModel {
    private import ISQ::*;
    private import SI::*;
    private import ScalarValues::*;
    private import VerificationCases::*;
    private import TrigFunctions::*;

    doc /* DSO-X2014A-FRA bench model v0.1: PC + Keysight DSO-X 2014A (WaveGen) + DUT, frequency response (Bode) analysis over Ethernet. Time units s only. USB is out of scope for v0.1 (noted, not modelled). */

    package Common {
        enum def Maturity { specified; designed; built; }
        enum def SourceKind { datasheet; productPage; programmersGuide; schematic; measurement; }
        enum def RigRole { deviceUnderTest; emulated; }
        enum def LanProtocol { vxi11; rawSocket; }
        enum def MeasurementMethod { scopeMeasureVamplitudePhase; waveformReadoutSineFit; }
        metadata def Source { attribute kind : SourceKind; attribute pointer : String; }
        metadata def Open { attribute decider : String; attribute question : String; }
        part def HardwareItem {
            attribute maturity : Maturity[0..1];
            attribute revision : String[0..1];
        }
    }

    package Items {
        enum def SweepCommandCode { requestConnect; requestDisconnect; requestStart; requestStop; requestReset; }
        item def ScpiCommand { attribute text : String; attribute expectsReply : Boolean; }
        item def ScpiReply { attribute text : String; attribute ok : Boolean; }
        item def AnalogWave {
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute frequency : FrequencyValue;
        }
        item def SweepConfig {
            attribute startFrequency : FrequencyValue;
            attribute stopFrequency : FrequencyValue;
            attribute pointsPerDecade : Positive;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute settleTime : DurationValue;
            attribute averages : Positive;
            attribute autoScale : Boolean;
            attribute visaAddress : String;
        }
        item def MeasurementPoint {
            attribute frequency : FrequencyValue;
            attribute gainDb : Real;
            attribute phaseDeg : Real;
            attribute vinAmpl : ElectricPotentialDifferenceValue;
            attribute voutAmpl : ElectricPotentialDifferenceValue;
            doc /* gainDb = 20*log10(voutAmpl/vinAmpl) in dB; phaseDeg is output relative to input in degrees. */
        }
        item def StimulusSetting {
            attribute frequency : FrequencyValue;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute outputOn : Boolean;
        }
        item def AcquireRequest {
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute frequency : FrequencyValue;
            attribute averages : Positive;
            attribute autoScale : Boolean;
        }
        item def SweepCommand { attribute code : SweepCommandCode; }
        item def SweepStatus { attribute stateName : String; attribute lastFault : String[0..1]; }
        item def ExportRequest { attribute path : String; }
    }

    package Interfaces {
        private import Items::*;
        port def EthernetPort { out item tx : ScpiCommand; in item rx : ScpiReply; }
        port def AnalogPort { out item sig : AnalogWave; }
        port def GroundPort { attribute isReference : Boolean = true; }
        port def LinkService { in item cmd : ScpiCommand; out item reply : ScpiReply; }
        port def WaveGenPort { in item setting : StimulusSetting; }
        port def AcquirePort { in item request : AcquireRequest; out item result : MeasurementPoint; }
        port def ControlPort { in item config : SweepConfig; in item command : SweepCommand; out item status : SweepStatus; }
        port def PointPort { out item point : MeasurementPoint; }
        port def ExportPort { out item request : ExportRequest; }
    }

    package Calcs {
        calc def DutTransferFunctionMagnitude {
            doc /* |H(s)| at s = j*2*pi*f. The functional form is DUT-specific; this def fixes the signature. */
            in frequency : FrequencyValue;
            return magnitude : Real;
        }
        calc def DutTransferFunctionPhase {
            doc /* arg H(s) at s = j*2*pi*f, in radians. */
            in frequency : FrequencyValue;
            return phase : Real;
        }
        calc def RcCornerFrequency {
            in r : ResistanceValue;
            in c : CapacitanceValue;
            return fc : FrequencyValue = 1 / (2 * 3.14159265358979 * r * c);
        }
        calc def RcExpectedGain {
            doc /* Expected |H| = 1/sqrt(1+(f/fc)^2), first-order RC low-pass. */
            in f : FrequencyValue;
            in fc : FrequencyValue;
            return gain : Real = 1 / ((1 + (f / fc) * (f / fc)) ** 0.5);
        }
        calc def RcExpectedPhase {
            doc /* Expected phase = -atan(f/fc), radians. */
            in f : FrequencyValue;
            in fc : FrequencyValue;
            return phase : Real = -atan(f / fc);
        }
    }

    package Software {
        private import Common::*;
        private import Items::*;
        private import Interfaces::*;

        part def InstrumentLink {
            doc /* VISA session, SCPI I/O and error reporting over the PC Ethernet port. LAN protocol is @Open on the instrument. */
            port lan : EthernetPort;
            port svc : LinkService;
            attribute visaAddress : String[0..1];
        }
        part def WaveGenControl {
            doc /* Sets frequency, amplitude, offset and output on/off of the WaveGen. */
            port link : ~LinkService;
            port ctl : WaveGenPort;
            attribute scpiContract : String[0..1] {
                @Open { decider = "owner"; question = "WaveGen SCPI commands (:WGEN subsystem): confirm from the 2000 X-Series programmer's guide before coding."; }
            }
        }
        part def ScopeAcquisition {
            doc /* Per-channel measurement of amplitude and phase. The method is an open decision between two options. */
            port link : ~LinkService;
            port acq : AcquirePort;
            attribute measurementMethod : MeasurementMethod[0..1] {
                @Open { decider = "owner"; question = "Option A: scope :MEASure VAMPlitude and phase; option B: waveform readout plus FFT or sine fit. Not chosen."; }
            }
            attribute scpiContract : String[0..1] {
                @Open { decider = "owner"; question = ":MEASure and :WAVeform command contracts: confirm from the programmer's guide."; }
            }
        }
        part def ResultStore {
            port ingest : ~PointPort;
            port feed : PointPort;
            attribute points : MeasurementPoint[0..*];
        }
        part def BodePlotView {
            doc /* Gain (dB) and phase (degrees) against log frequency, updated per point. */
            port feed : ~PointPort;
        }
        part def CsvExporter {
            doc /* Column order of the CSV: frequency, gainDb, phaseDeg, vinAmpl, voutAmpl. */
            port feed : ~PointPort;
            port req : ~ExportPort;
        }
        part def MainWindow {
            doc /* Desktop GUI on the PC: sweep settings, connect, start, stop, plot, export. */
            port ctl : ~ControlPort;
            port exportReq : ExportPort;
        }

        enum def SweepFault { connectFailed; linkError; instrumentDisconnected; acquisitionFailed; clipping; }
        enum def SweepResponse { goToFailedState; stopAndOutputOff; retryPoint; reportOnly; }
        attribute def SweepFailureMode {
            attribute fault : SweepFault;
            attribute response : SweepResponse;
            attribute outputOffFirst : Boolean;
        }

        attribute def ConnectRequested;
        attribute def Connected;
        attribute def ConnectFailed;
        attribute def StartSweep;
        attribute def SweepFinished;
        attribute def StopRequested;
        attribute def DisconnectRequested;
        attribute def LinkError;
        attribute def InstrumentDisconnected;
        attribute def ResetRequested;

        part def SweepEngine {
            port ctl : ControlPort;
            port wg : ~WaveGenPort;
            port acq : ~AcquirePort;
            port pts : PointPort;
            attribute connectTimeout : DurationValue[0..1] {
                @Open { decider = "owner"; question = "Connect timeout in s."; }
            }
            attribute pausedStateWanted : Boolean[0..1] {
                @Open { decider = "owner"; question = "Is a paused state needed in v0.1?"; }
            }
            attribute unknownEvent : String = "ignore";
            attribute failTable : SweepFailureMode[0..*];
            state def SweepStates {
                doc /* Events: ConnectRequested, Connected, ConnectFailed, StartSweep, SweepFinished, StopRequested, DisconnectRequested, LinkError, InstrumentDisconnected, ResetRequested. A pair with no row is ignored. WaveGen output is switched off on every exit from sweeping and on entry to failed. */
                entry; then idle;
                state idle;
                state connecting;
                state ready;
                state sweeping;
                state complete;
                state failed;
                transition first idle accept ConnectRequested then connecting;
                transition first connecting accept Connected then ready;
                transition first connecting accept ConnectFailed then failed;
                transition first ready accept StartSweep then sweeping;
                transition first ready accept DisconnectRequested then idle;
                transition first ready accept LinkError then failed;
                transition first sweeping accept SweepFinished then complete;
                transition first sweeping accept StopRequested then ready;
                transition first sweeping accept LinkError then failed;
                transition first sweeping accept InstrumentDisconnected then failed;
                transition first complete accept StartSweep then sweeping;
                transition first complete accept DisconnectRequested then idle;
                transition first failed accept ResetRequested then idle;
            }
            exhibit state states : SweepStates;
        }
    }

    package Hardware {
        private import Common::*;
        private import Items::*;
        private import Interfaces::*;
        private import Calcs::*;

        part def WaveGen {
            doc /* Built-in WaveGen of the DSO-X 2014A. The Keysight 2000 X-Series data sheet describes a 20 MHz function generator (sine, square, ramp, pulse, DC, noise) enabled by the DSOX2WAVEGEN option; the sine frequency range and amplitude range of this unit are not confirmed here, so they stay unset. */
            @Source { kind = SourceKind::datasheet; pointer = "https://www.keysight.com/us/en/assets/7018-02733/data-sheets/5990-6618.pdf (WaveGen section, 20 MHz function generator, option DSOX2WAVEGEN)"; }
            port genOut : AnalogPort;
            attribute installed : Boolean[0..1] {
                @Open { decider = "owner"; question = "Is the WaveGen option licensed on the owner's unit? Confirm on the unit."; }
            }
            attribute sineFrequencyMax : FrequencyValue[0..1] {
                @Open { decider = "owner"; question = "WaveGen sine frequency range of the 2000 X-Series: confirm from the programmer's guide or data sheet table."; }
            }
            attribute amplitudeMax : ElectricPotentialDifferenceValue[0..1] {
                @Open { decider = "owner"; question = "WaveGen amplitude range, load dependent: confirm from a Keysight source."; }
            }
        }

        part def DsoX2014A :> HardwareItem {
            @Source { kind = SourceKind::productPage; pointer = "https://www.keysight.com/us/en/product/DSOX2014A (100 MHz, 4 analog channels, 2 GSa/s, 8 bit)"; }
            attribute :>> maturity = Maturity::built;
            attribute :>> revision = "DSOX2014A, firmware version not recorded";
            attribute bandwidth : FrequencyValue = 100000000 [Hz];
            attribute analogChannels : Natural = 4;
            attribute sampleRateMax : Natural = 2000000000;
            doc /* sampleRateMax is in samples per second. */
            attribute memoryDepth : Natural[0..1] {
                @Open { decider = "owner"; question = "Sample memory depth: confirm from a Keysight source."; }
            }
            attribute lanOnThisUnit : Boolean[0..1] {
                @Open { decider = "owner"; question = "Keysight fact sheet lists LAN as optional on the 2000 X-Series; confirm LAN on the owner's unit."; }
            }
            attribute lanProtocol : LanProtocol[0..1] {
                @Open { decider = "owner"; question = "VXI-11 or raw socket; no Keysight source confirmed which the 2000 X-Series LAN supports."; }
            }
            port lan : ~EthernetPort;
            port ch1 : ~AnalogPort;
            port ch2 : ~AnalogPort;
            port gnd : GroundPort;
            part waveGen : WaveGen;
        }

        part def TwoPortDut :> HardwareItem {
            doc /* Generic two-port device under test. inTap and outTap are the observable nodes the scope probes; probe loading is not modelled. */
            attribute :>> maturity = Maturity::specified;
            port sigIn : ~AnalogPort;
            port sigOut : AnalogPort;
            port inTap : AnalogPort;
            port outTap : AnalogPort;
            port gnd : GroundPort;
            attribute maxInputVoltage : ElectricPotentialDifferenceValue[0..1] {
                @Open { decider = "owner"; question = "Maximum safe input voltage of the DUT: undefined until the DUT is named."; }
            }
            attribute inputImpedance : ResistanceValue[0..1] {
                @Open { decider = "owner"; question = "DUT input impedance: undefined."; }
            }
            attribute outputImpedance : ResistanceValue[0..1] {
                @Open { decider = "owner"; question = "DUT output impedance: undefined."; }
            }
        }

        part def RcLowPassDut :> TwoPortDut {
            doc /* Reference DUT for self-check: first-order RC low-pass. R and C are example-only values, not a real part. */
            attribute r : ResistanceValue = 1000 [ohm];
            attribute c : CapacitanceValue = 0.0000001 [F];
            attribute fc : FrequencyValue = RcCornerFrequency(r, c);
        }

        part def PcHost :> HardwareItem {
            doc /* Host computer running the FRA software and GUI. Ethernet (LAN, TCP/IP, SCPI via VISA) is the v0.1 link; USB is out of scope for v0.1. */
            attribute :>> maturity = Maturity::specified;
            port lan : EthernetPort;
            part instrumentLink : Software::InstrumentLink;
            part waveGenControl : Software::WaveGenControl;
            part scopeAcquisition : Software::ScopeAcquisition;
            part sweepEngine : Software::SweepEngine;
            part resultStore : Software::ResultStore;
            part bodePlotView : Software::BodePlotView;
            part csvExporter : Software::CsvExporter;
            part mainWindow : Software::MainWindow;
            bind lan = instrumentLink.lan;
            connect waveGenControl.link to instrumentLink.svc;
            connect scopeAcquisition.link to instrumentLink.svc;
            connect sweepEngine.wg to waveGenControl.ctl;
            connect sweepEngine.acq to scopeAcquisition.acq;
            connect sweepEngine.pts to resultStore.ingest;
            connect resultStore.feed to bodePlotView.feed;
            connect resultStore.feed to csvExporter.feed;
            connect mainWindow.ctl to sweepEngine.ctl;
            connect mainWindow.exportReq to csvExporter.req;
        }
    }

    package Bench {
        private import Common::*;
        private import Hardware::*;
        part def BenchConfiguration {
            doc /* Bench configuration: PC, DSO-X 2014A with WaveGen, DUT. Probe attenuation and loading are not modelled. */
            attribute probeLoading : String[0..1] {
                @Open { decider = "owner"; question = "Probe attenuation and loading effect on the DUT: not modelled yet."; }
            }
            part pc : PcHost;
            part dso : DsoX2014A;
            part dut : RcLowPassDut {
                doc /* v0.1 bench uses the RC reference DUT for self-check; substitute any TwoPortDut specialisation. */
                attribute rigRole : RigRole = RigRole::deviceUnderTest;
            }
            connect pc.lan to dso.lan;
            connect dso.waveGen.genOut to dut.sigIn;
            connect dut.inTap to dso.ch1;
            connect dut.outTap to dso.ch2;
            connect dso.gnd to dut.gnd;
        }
    }

    package System {
        part bench : Bench::BenchConfiguration;
    }

    package Requirements {
        private import Software::*;
        private import Hardware::*;

        requirement def LogSweep {
            attribute requirementId = "FRA-REQ-01";
            subject s : SweepEngine;
            doc /* The sweep engine shall run a logarithmic frequency sweep from the start frequency to the stop frequency with the points per decade set by the user. */
            doc /* Why: the user needs coverage of the DUT band at a chosen density. */
        }
        requirement def SineStimulus {
            attribute requirementId = "FRA-REQ-02";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall output a sine stimulus with the user amplitude and offset. */
            doc /* Why: gain and phase need a known excitation level. */
        }
        requirement def ChannelSelect {
            attribute requirementId = "FRA-REQ-03";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall measure the input on the user-chosen input channel and the output on the user-chosen output channel. */
            doc /* Why: the DUT nodes are probed on different channels per bench. */
        }
        requirement def GainPhasePerPoint {
            attribute requirementId = "FRA-REQ-04";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall produce gain in dB and phase in degrees for every frequency point. */
            doc /* Why: these are the Bode plot quantities. */
        }
        requirement def LivePlot {
            attribute requirementId = "FRA-REQ-05";
            subject p : BodePlotView;
            doc /* The plot view shall update the Bode plot after each measured point. */
            doc /* Why: the user watches progress and aborts early on a bad setup. */
        }
        requirement def CsvExport {
            attribute requirementId = "FRA-REQ-06";
            subject e : CsvExporter;
            doc /* The exporter shall write the measured points to a CSV file. */
            doc /* Why: results are analysed outside the tool. */
        }
        requirement def LanConnect {
            attribute requirementId = "FRA-REQ-07";
            subject l : InstrumentLink;
            doc /* The instrument link shall connect to the oscilloscope over Ethernet (LAN) using a VISA address given by the user. */
            doc /* Why: Ethernet is the v0.1 link; USB is out of scope. */
        }
        requirement def SafeStop {
            attribute requirementId = "FRA-REQ-08";
            subject s : SweepEngine;
            doc /* The sweep engine shall switch the WaveGen output off on every exit from the sweeping state (stop, error, disconnect). */
            doc /* Why: a stuck stimulus can overdrive the DUT. */
        }
        requirement def SettleAverage {
            attribute requirementId = "FRA-REQ-09";
            subject s : SweepEngine;
            doc /* The sweep engine shall wait the user-set settle time and average the user-set number of acquisitions at each point. */
            doc /* Why: the DUT and the measurement need time to reach steady state. */
        }
        requirement def AutoScale {
            attribute requirementId = "FRA-REQ-10";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall adjust the vertical scale of each used channel so the signal is not clipped. */
            doc /* Why: clipping corrupts amplitude and phase. */
        }
        requirement def RcMatchesExpected {
            attribute requirementId = "FRA-REQ-11";
            subject d : RcLowPassDut;
            attribute tolerance : Real[0..1] {
                @Open { decider = "owner"; question = "Tolerance for measured versus expected Bode curve (dB and degrees)."; }
            }
            doc /* The measured Bode curve of the RC reference DUT shall match the expected curve (|H| = 1/sqrt(1+(f/fc)^2), phase = -atan(f/fc)) within the tolerance. */
            doc /* Why: self-check of the whole measurement chain. */
        }

        requirement logSweep : LogSweep;
        requirement sineStimulus : SineStimulus;
        requirement channelSelect : ChannelSelect;
        requirement gainPhasePerPoint : GainPhasePerPoint;
        requirement livePlot : LivePlot;
        requirement csvExport : CsvExport;
        requirement lanConnect : LanConnect;
        requirement safeStop : SafeStop;
        requirement settleAverage : SettleAverage;
        requirement autoScale : AutoScale;
        requirement rcMatchesExpected : RcMatchesExpected;

        satisfy logSweep by System::bench.pc.sweepEngine;
        satisfy sineStimulus by System::bench.pc.waveGenControl;
        satisfy channelSelect by System::bench.pc.scopeAcquisition;
        satisfy gainPhasePerPoint by System::bench.pc.scopeAcquisition;
        satisfy livePlot by System::bench.pc.bodePlotView;
        satisfy csvExport by System::bench.pc.csvExporter;
        satisfy lanConnect by System::bench.pc.instrumentLink;
        satisfy safeStop by System::bench.pc.sweepEngine;
        satisfy settleAverage by System::bench.pc.sweepEngine;
        satisfy autoScale by System::bench.pc.scopeAcquisition;
        satisfy rcMatchesExpected by System::bench.dut;
    }

    package Verification {
        private import Software::*;
        private import Hardware::*;
        private import Requirements::*;

        verification def VerifyLogSweep { subject s : SweepEngine; objective { verify requirement logSweep; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Not a hardware result. */ }
        verification def VerifySineStimulus { subject w : WaveGenControl; objective { verify requirement sineStimulus; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, read back with the scope. */ }
        verification def VerifyChannelSelect { subject a : ScopeAcquisition; objective { verify requirement channelSelect; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, swap channels. */ }
        verification def VerifyGainPhase { subject a : ScopeAcquisition; objective { verify requirement gainPhasePerPoint; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic waveforms, then bench. */ }
        verification def VerifyLivePlot { subject p : BodePlotView; objective { verify requirement livePlot; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host. */ }
        verification def VerifyCsvExport { subject e : CsvExporter; objective { verify requirement csvExport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. */ }
        verification def VerifyLanConnect { subject l : InstrumentLink; objective { verify requirement lanConnect; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: bench. */ }
        verification def VerifySafeStop { subject s : SweepEngine; objective { verify requirement safeStop; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host for stop and error paths; bench for cable pull. */ }
        verification def VerifySettleAverage { subject s : SweepEngine; objective { verify requirement settleAverage; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. */ }
        verification def VerifyAutoScale { subject a : ScopeAcquisition; objective { verify requirement autoScale; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench with a large stimulus. */ }
        verification def VerifyRcCurve { subject d : RcLowPassDut; objective { verify requirement rcMatchesExpected; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. Compare the measured curve with RcExpectedGain and RcExpectedPhase; tolerance is @Open. */ }
    }
}
