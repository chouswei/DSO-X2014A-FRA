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
        enum def LanProtocol { rawSocket; }
        enum def MeasurementMethod { waveformReadoutSineFit; }
        metadata def Source { attribute kind : SourceKind; attribute pointer : String; }
        metadata def OpenDecision { attribute decider : String; attribute question : String; }
        metadata def Decision { attribute decider : String; attribute decidedAt : String; attribute choice : String; attribute reason : String; attribute removedOption : String; }
        part def HardwareItem {
            attribute maturity : Maturity[0..1];
            attribute revision : String[0..1];
        }
        part def Operator {
            doc /* The person who runs the bench from the PC GUI. Outside the system; appears as the actor of the use cases. */
        }
        part def ControlAgent {
            doc /* A script or an AI agent that runs the bench through the command-line interface (CliFrontEnd) with no person at the keyboard. Outside the system; appears as the actor of the use case AgentRunsSweepFromCli. */
        }
    }

    package Items {
        enum def SweepCommandCode { requestConnect; requestDisconnect; requestStart; requestStop; requestReset; requestConfigure; requestAppExit; }
        // Where the state of the sweep controller shows to the user (SweepStatus.stateName).
        enum def SweepFault { startRefused; connectFailed; linkError; instrumentDisconnected; acquisitionFailed; clipping; retryLimitReached; commandTimeout; pointTimeout; samplingRefused; }
        enum def SweepStateName { idle; connecting; ready; sweeping; complete; failed; }
        // Why a start request was refused (FRA-SWP-06, FRA-SWP-07, FRA-SWP-14).
        enum def StartRefusal { refusedBadSettings; refusedInstrumentLimit; refusedStimulusLimit; refusedLimitsUnset; refusedNotReady; }
        enum def CommandResult { applied; refused; linkDead; timedOut; }
        enum def AcquireResult { acquired; acquisitionFailed; clipped; linkDead; timedOut; samplingRefused; }
        enum def ExportOutcome { exported; refusedNoPoints; refusedPathInvalid; refusedWriteFailed; refusedFileExists; }
        enum def SelfCheckResult { pass; fail; notChecked; }
        // Result of one set-output command to the WaveGen (M2).
        enum def SetOutputResult { applied; refused; linkDead; timedOut; }
        // Load setting of the WaveGen output (S1): the amplitude at the DUT depends on it.
        enum def OutputLoad { fiftyOhm; highImpedance; }
        enum def LinkEventKind { connected; failed; error; lost; timedOut; }
        enum def OpenResult { opened; refusedByHost; timedOut; invalidAddress; }
        enum def AcquireFaultKind { acquisitionFailed; clipped; samplingRefused; }
        // Probe ratio setting of one scope channel (FRA-ACQ-10): x1 reads the signal as is, x10 reads one tenth of it.
        enum def ProbeRatio { x1; x10; }
        // What the user sees of the sweep controller (MainWindow.displayState).
        enum def CliCommand { identify; sweep; selfCheck; exportResults; status; }
        enum def CliExitCode { success; usageError; connectionFailure; sweepRefused; aborted; safeStopFailed; }
        enum def GuiDisplayState { disconnected; connecting; idle; sweeping; done; }
        item def ScpiCommand {
            doc /* suppressTimeoutEvent is true for the safe-off command: when it times out the link raises no timedOut link event (FRA-SAFE-07); the caller gets the result timedOut instead. */
            attribute text : String;
            attribute expectsReply : Boolean;
            attribute suppressTimeoutEvent : Boolean = false;
        }
        item def ScpiReply {
            doc /* A reply carries either text (a text reply) or data (a binary waveform block, an IEEE 488.2 definite-length block: the # header, the digit count, the byte count, then the bytes), never both (FRA-LINK-09). data holds one octet per element, 0 to 255, without the header. Whether a reply is a block follows the command (table entry), not the reply bytes. */
            attribute text : String[0..1];
            attribute data : Natural[0..*];
            attribute ok : Boolean;
        }
        item def AnalogWave {
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute frequency : FrequencyValue;
        }
        item def InstrumentLimits {
            doc /* Instrument and DUT limits that the start check needs (FRA-SWP-07, FRA-SWP-14). The software has no query for them: the user (or a saved bench setup) supplies them, filled from WaveGen, DsoX2014A and TwoPortDut. The amplitude pair is the one of the chosen output load (WaveGen.amplitudeMin/Max for 50 ohm, amplitudeMinHighZ/MaxHighZ for high impedance). An unset waveGenAmplitudeMax or dutMaxInput refuses the start (refusedLimitsUnset); an unset sine minimum or maximum or impedance does not (the frequency check is then unchecked; an unset impedance gives the conservative bound Vdut = Vopen). */
            attribute waveGenAmplitudeMin : ElectricPotentialDifferenceValue[0..1];
            attribute waveGenAmplitudeMax : ElectricPotentialDifferenceValue[0..1];
            attribute waveGenSineMin : FrequencyValue[0..1];
            attribute waveGenSineMax : FrequencyValue[0..1];
            attribute analogChannels : Natural[0..1];
            attribute dutMaxInput : ElectricPotentialDifferenceValue[0..1];
            attribute sourceImpedance : ResistanceValue[0..1];
            attribute dutInputImpedance : ResistanceValue[0..1];
        }
        item def SweepConfig {
            doc /* Range rules (S2). Values not yet set are unchecked: the rules hold only for values that are set. The rules that need an instrument limit (start and stop frequency against the WaveGen range, channel numbers against the channel count) are in FRA-SWP-07. amplitude is peak-to-peak (Vpp), at the output load given by outputLoad. inputProbe and outputProbe are the probe ratio settings of the input and output channel (FRA-ACQ-10). */
            attribute startFrequency : FrequencyValue;
            attribute stopFrequency : FrequencyValue;
            attribute pointsPerDecade : Positive;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute outputLoad : OutputLoad;
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute inputProbe : ProbeRatio = ProbeRatio::x1;
            attribute outputProbe : ProbeRatio = ProbeRatio::x1;
            attribute settleTime : DurationValue;
            doc /* A probe ratio not given by the user is x1 on each channel, so each channel has its own setting and none is shared (FRA-ACQ-10, FRA-ACQ-11). */
            attribute averages : Positive;
            attribute autoScale : Boolean;
            attribute hostAddress : String;
            attribute tcpPort : Natural[0..1];
            item limits : InstrumentLimits;
            assert constraint startBelowStop { startFrequency < stopFrequency }
            assert constraint countsAtLeastOne { pointsPerDecade >= 1 and averages >= 1 }
            assert constraint settleNotNegative { settleTime >= 0 [s] }
            assert constraint channelsDiffer { inputChannel != outputChannel }
        }
        item def MeasurementPoint {
            attribute frequency : FrequencyValue;
            attribute gainDb : Real;
            attribute phaseDeg : Real;
            attribute vinAmpl : ElectricPotentialDifferenceValue;
            attribute voutAmpl : ElectricPotentialDifferenceValue;
            attribute clipped : Boolean = false;
            attribute valid : Boolean = true;
            attribute fitResidual : Real[0..1];
            attribute actualFrequency : FrequencyValue[0..1];
            doc /* actualFrequency is the frequency the WaveGen actually set (the read-back, FRA-STIM-08), while frequency stays the requested one; unset when no read-back was made. */
            doc /* Complex transfer H = Vout / Vin, the ratio of the averaged phasors (FRA-SWP-05, FRA-ANA-05). gainDb = 20*log10(|H|) = 20*log10(voutAmpl/vinAmpl) in dB; phaseDeg = atan2(Im H, Re H) converted to degrees, which is phi_out - phi_in wrapped to (-180, 180]. vinAmpl and voutAmpl are the peak amplitudes of the sine fits (peak, not peak-to-peak), scaled by each channel's own probe ratio (FRA-ACQ-10). gainDb and phaseDeg have the channel skew correction subtracted (FRA-ANA-08). Both channels come from one acquisition (FRA-ACQ-07); averaging is done once, in the acquisition, on complex phasors, never on gainDb or phaseDeg. clipped is true when a record of the point was clipped (FRA-ACQ-08); the point is kept and flagged. valid is false when vinAmpl is below the input amplitude floor (FRA-ANA-06) or fitResidual is above the residual limit (FRA-ANA-07); gainDb and phaseDeg are then not meaningful and the plot and the CSV show them as empty. fitResidual is the rms of the fit residual relative to the fitted amplitude, the larger of the two channels. */
        }
        item def StimulusSetting {
            doc /* amplitude is peak-to-peak (Vpp) at the output load given by outputLoad; the peak is amplitude / 2. */
            attribute frequency : FrequencyValue;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute outputLoad : OutputLoad;
            attribute outputOn : Boolean;
        }
        item def OutputReply {
            attribute result : SetOutputResult;
            attribute actualFrequency : FrequencyValue[0..1];
            doc /* actualFrequency is the frequency the WaveGen actually set, read back after the frequency setting (FRA-STIM-08); the sweep engine passes it on in AcquireRequest.actualFrequency. Unset when the setting did not change the frequency or was not applied. */
        }
        item def WaveformRecord {
            doc /* One transferred record of one channel, as the sine fit takes it. Sample values are in volts after the scaling (preamble) is applied; the raw scaling fields are kept so the fit can be tested on the host with synthetic records. Record length and time base follow the sampling rule (ScopeAcquisition minCycles, minPointsPerCycle; FRA-ACQ-09). */
            attribute channel : Positive;
            attribute sampleInterval : DurationValue[0..1];
            attribute pointCount : Natural[0..1];
            attribute yIncrement : Real[0..1];
            attribute yOrigin : Real[0..1];
            attribute samples : Real[0..*];
            attribute actualFrequency : FrequencyValue[0..1];
            doc /* actualFrequency is the frequency the WaveGen actually set, copied from AcquireRequest.actualFrequency; the sine fit uses it (FRA-SWP-13). */
        }
        item def CsvLayout {
            doc /* Layout of the exported CSV (FRA-EXP-03). The header names carry the units; phase is in degrees, positive when the output leads the input. */
            attribute headerRow : Boolean = true;
            attribute headerNames : String = "frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid";
            attribute delimiter : String = ",";
            attribute decimalMark : String = ".";
            attribute encoding : String = "UTF-8 without byte order mark";
            attribute lineEnding : String = "CRLF";
            attribute emptyForInvalid : Boolean = true;
        }
        item def AcquireRequest {
            doc /* One request gives one averaged point: the acquisition takes the number of averages asked for, each average one acquisition of both channels (same trigger, same time base), so the phase between the channels is valid, and returns one MeasurementPoint (averaging owner: the acquisition, FRA-SWP-05). inputProbe and outputProbe are the probe ratios of the two channels; the acquisition uses each channel's own ratio (FRA-ACQ-10). */
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute inputProbe : ProbeRatio;
            attribute outputProbe : ProbeRatio;
            attribute frequency : FrequencyValue;
            attribute actualFrequency : FrequencyValue[0..1];
            attribute averages : Positive;
            doc /* frequency is the requested one; actualFrequency is the read-back of the WaveGen (OutputReply.actualFrequency, FRA-STIM-08) and is copied to the WaveformRecord and MeasurementPoint of the point. */
            attribute autoScale : Boolean;
        }
        item def AcquireFault { attribute kind : AcquireFaultKind; attribute detail : String[0..1]; }
        item def SkewCorrection {
            doc /* Stored correction of one frequency, from the through-connection reference run (FRA-CHK-05): the reading with CH1 and CH2 on the same node. FRA-ANA-08 subtracts it from every result. The channel time offset dt (UNKNOWN until measured) gives a phase error of 360 * f * dt degrees at frequency f (derived; example only: dt = 1 ns gives 0.036 degrees at 100 kHz and 3.6 degrees at 10 MHz). */
            attribute frequency : FrequencyValue;
            attribute gainDb : Real;
            attribute phaseDeg : Real;
        }
        item def OpenRequest { attribute hostAddress : String; attribute tcpPort : Natural[0..1]; attribute timeout : DurationValue[0..1]; }
        item def OpenReply { attribute result : OpenResult; }
        item def CloseRequest { attribute orderly : Boolean; }
        item def LinkEvent {
            doc /* Mapping to the sweep controller events: connected = Connected, failed = ConnectFailed, error = LinkError, lost = InstrumentDisconnected, timedOut = CommandTimedOut. The link is the only producer of CommandTimedOut (FRA-LINK-06). */
            attribute kind : LinkEventKind;
            attribute identification : String[0..1];
            doc /* identification is the instrument's ID reply (the answer to the identity query); the sweep engine sets it on the event connected only, and the CLI identify command reads it through the worker interface (Decision on SweepEngine). */
            attribute detail : String[0..1];
        }
        item def SweepCommand {
            doc /* Command-to-event mapping, the one table: requestConnect = ConnectRequested; requestDisconnect = DisconnectRequested; requestStart = StartSweep; requestStop = StopRequested; requestReset = ResetRequested; requestConfigure = ConfigureRequested; requestAppExit = AppExitRequested. The other events (Connected, ConnectFailed, LinkError, InstrumentDisconnected, CommandTimedOut, PointTimedOut, RetryLimitReached, SweepFinished, AcquisitionFailed, Clipped and the internal point events) come from the link, the timers or the engine itself, not from a command. */
            attribute code : SweepCommandCode;
        }
        item def SweepStatus {
            attribute stateName : SweepStateName;
            attribute lastFault : SweepFault[0..1];
            attribute startRefusal : StartRefusal[0..1];
            attribute lastWarning : AcquireFaultKind[0..1];
            attribute pointIndex : Natural[0..1];
            attribute pointCount : Natural[0..1];
            attribute outputStateUnknown : Boolean;
            doc /* outputStateUnknown is true when the last output-off command could not be delivered (result linkDead or timedOut); the GUI shows "output state unknown" until a later off is applied. */
        }
        item def CliResult {
            doc /* The one JSON object a CLI command writes to stdout (FRA-CLI-04). exitCode is the documented exit code of the same run (FRA-CLI-05). startRefusal is set when exitCode = sweepRefused; lastFault and outputStateUnknown come from the last SweepStatus. A command that fails before it has a SweepStatus leaves them out. selfCheckResult is set only by the selfCheck command. */
            attribute command : CliCommand;
            attribute ok : Boolean;
            attribute exitCode : CliExitCode;
            attribute startRefusal : StartRefusal[0..1];
            attribute lastFault : SweepFault[0..1];
            attribute outputStateUnknown : Boolean[0..1];
            attribute selfCheckResult : SelfCheckResult[0..1];
            attribute pointCount : Natural[0..1];
            attribute detail : String[0..1];
        }
        item def ExportRequest { attribute path : String; attribute overwriteConfirmed : Boolean = false; }
        item def ExportReply { attribute result : ExportOutcome; }
    }

    package Interfaces {
        private import Items::*;
        port def EthernetPort { out item tx : ScpiCommand; in item rx : ScpiReply; }
        port def AnalogPort { out item sig : AnalogWave; }
        port def GroundPort { attribute isReference : Boolean = true; }
        port def LinkService { in item cmd : ScpiCommand; out item reply : ScpiReply; }
        // openReply only acknowledges that the open was started; the outcome is reported once, as a link event (connected or failed).
        port def LinkControl { in item open : OpenRequest; in item close : CloseRequest; out item openReply : OpenReply; }
        port def LinkEventPort { out item evt : LinkEvent; }
        port def WaveGenPort { in item setting : StimulusSetting; out item reply : OutputReply; }
        port def AcquirePort { in item request : AcquireRequest; out item result : MeasurementPoint; out item fault : AcquireFault; }
        // ControlPort.command accepts a SweepCommand or a sweep setup (SweepConfig on config); a setup is its own message, separate from start. The worker interface (WorkerFacade): post a command or a setup, drain status and point events, shut down; semantics in the Decisions on SweepEngine and in FRA-SWP-15 to FRA-SWP-19.
        port def ControlPort { in item config : SweepConfig; in item command : SweepCommand; out item status : SweepStatus; }
        port def PointPort { out item point : MeasurementPoint; }
        port def ExportPort { out item request : ExportRequest; in item reply : ExportReply; }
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
        calc def SweepFrequencyCount {
            doc /* Number of points of the log sweep: N = floor(pointsPerDecade * log10(stop / start)) + 1 (FRA-SWP-12). */
            in start : FrequencyValue;
            in stop : FrequencyValue;
            in pointsPerDecade : Real;
            return count : Natural;
        }
        calc def SweepFrequency {
            doc /* Frequency of point i, i = 0 .. N-1: f_i = start * 10 ** (i / pointsPerDecade). The stop frequency is appended as the last point when f_(N-1) is below stop, so the sweep always ends at stop (FRA-SWP-12). The instrument rounds the set frequency; the engine reads back the actual frequency and uses it in the fit (FRA-SWP-13). */
            in start : FrequencyValue;
            in index : Real;
            in pointsPerDecade : Real;
            return f : FrequencyValue = start * 10 ** (index / pointsPerDecade);
        }
        calc def VoltageAtDutInput {
            doc /* Voltage at the DUT input: Vdut = Vopen * Zin / (Zsource + Zin), the divider of the WaveGen source impedance (WaveGen.sourceImpedance) and the DUT input impedance (TwoPortDut.inputImpedance). Vopen is the open-circuit (high impedance) level. The output load setting (OutputLoad) only scales the amplitude the WaveGen displays and sets, assuming that load: with the 50 ohm setting the set amplitude is the level at a 50 ohm load, so the open-circuit level is twice the set value; with the high impedance setting it is the open-circuit level. The actual DUT voltage follows this divider with the real DUT input impedance, not the setting. Because the scope measures the DUT input on its own channel and gain = Aout/Ain, the source impedance does not bias the measured gain or phase; it changes only the stimulus level actually applied, the DUT maximum input check (FRA-SWP-14) and the signal level on the input channel. With an impedance unset, the check uses Vdut = Vopen (zin much larger than zsource), the conservative upper bound. */
            in vopen : ElectricPotentialDifferenceValue;
            in zin : ResistanceValue;
            in zsource : ResistanceValue;
            return vdut : ElectricPotentialDifferenceValue = vopen * zin / (zsource + zin);
        }
        calc def DividerRatio {
            doc /* Divider ratio Zin / (Zsource + Zin) of VoltageAtDutInput, as a number. FRA-SWP-14 uses it when both impedances are set and takes 1 otherwise. */
            in zin : ResistanceValue;
            in zsource : ResistanceValue;
            return ratio : Real = zin / (zsource + zin);
        }
        calc def CyclesPerRecord {
            doc /* Number of stimulus cycles in one record: cycles = Nsamples * f / fs, with Nsamples the points of the record, f the stimulus frequency and fs the sample rate (FRA-ACQ-09). */
            in nSamples : Real;
            in f : FrequencyValue;
            in fs : FrequencyValue;
            return cycles : Real = nSamples * f / fs;
        }
        calc def PointsPerCycle {
            doc /* Number of sample points in one stimulus cycle: fs / f (FRA-ACQ-09). */
            in f : FrequencyValue;
            in fs : FrequencyValue;
            return points : Real = fs / f;
        }
        calc def RcCornerFrequency {
            in r : ResistanceValue;
            in c : CapacitanceValue;
            return fc : FrequencyValue = 1 / (2 * 3.14159265358979 * r * c);
        }
        calc def RcExpectedGain {
            doc /* Expected |H| = 1/sqrt(1+(f/fc)^2), first-order RC low-pass. Linear, not dB. */
            in f : FrequencyValue;
            in fc : FrequencyValue;
            return gain : Real = 1 / ((1 + (f / fc) * (f / fc)) ** 0.5);
        }
        calc def RcExpectedPhase {
            doc /* Expected phase = -arctan(f/fc) in RADIANS. The measured phase is in degrees; the self-check converts with degrees = radians * 180 / pi (FRA-CHK-02). */
            in f : FrequencyValue;
            in fc : FrequencyValue;
            return phase : Real = -arctan(f / fc);
        }
    }

    package Software {
        private import Common::*;
        private import Items::*;
        private import Interfaces::*;

        part def InstrumentLink {
            doc /* Raw TCP socket session (host address and TCP port), SCPI I/O and error reporting over the PC Ethernet port. The LAN protocol is a raw TCP socket carrying SCPI (see the Decision on DsoX2014A.lanProtocol). The sweep engine opens and closes the session through ctl (open with address, port and timeout; close) and receives connected, failed, error and lost through events (M3). One owner serialises the commands of the single session: the measurement worker (see the Decision on SweepEngine); no other thread touches the socket (FRA-LINK-08). The link is the only producer of the link event timedOut (CommandTimedOut); the safe-off command carries suppressTimeoutEvent, so its timeout raises no event (FRA-SAFE-07). */
            port lan : EthernetPort;
            port svc : LinkService;
            port ctl : LinkControl;
            port events : LinkEventPort;
            attribute hostAddress : String[0..1];
            attribute tcpPort : Natural[0..1] = 5025 {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 15:48 UTC+8"; choice = "Default TCP port 5025 for the raw SCPI socket, confirmed on hardware (a DSO-X 2014A answered *IDN? on port 5025 and a through check passed)"; reason = "Owner card pick D-PORT; 5025 is the usual raw SCPI socket port, and it is confirmed on hardware (FRA-CHK-06 to FRA-CHK-09 describe the bench check). It stays the default; the user can change it."; removedOption = "No default port"; }
            }
            attribute commandTimeout : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Per-command reply timeout in s for one SCPI exchange (M6): value not set. On expiry the link raises the link event timedOut (CommandTimedOut), except for the safe-off command (FRA-LINK-06, FRA-SAFE-07)."; }
            }
        }
        part def WaveGenControl {
            doc /* Sets frequency, amplitude (peak-to-peak), offset, output load and output on/off of the WaveGen, and answers each setting with an OutputReply. The stimulus is checked against the limits before the sweep starts (FRA-SWP-14). */
            port link : ~LinkService;
            port ctl : WaveGenPort;
            attribute scpiContract : String[0..1] {
                @OpenDecision { decider = "owner"; question = "WaveGen SCPI commands (:WGEN subsystem): confirm from the 2000 X-Series programmer's guide before coding."; }
            }
        }
        part def ScopeAcquisition {
            doc /* Per-channel measurement of amplitude and phase. Method: one stopped or single acquisition of both channels (same trigger and time base) is transferred to the PC; the PC fits a sine at the stimulus frequency to each record (least-squares 3-parameter sine fit at known frequency). Records of the two channels never come from different acquisitions. Gain = 20*log10(Aout/Ain) dB; phase = phi_out - phi_in, wrapped to (-180, 180] deg. With several averages, this part loops the acquisitions of one request, averages the complex phasors, then takes H = Vout/Vin, gain = 20*log10(|H|) and phase = atan2(Im H, Re H) (averaging owner, FRA-SWP-05, FRA-ANA-05). The time base and record length of each point follow the sampling rule (FRA-ACQ-09); each channel is scaled by its own probe ratio (FRA-ACQ-10); the stored channel correction is subtracted from each result (FRA-ANA-08). A failed acquisition is reported on acq.fault; a clipped record is reported on acq.fault and the point is returned with clipped = true. The sine fit itself is the host-testable action FitSine (input: WaveformRecord, no instrument access); the transfer of records is the only instrument-facing part. */
            port link : ~LinkService;
            port acq : AcquirePort;
            attribute measurementMethod : MeasurementMethod[0..1] = MeasurementMethod::waveformReadoutSineFit {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 14:25 UTC+8"; choice = "Read the waveforms to the PC and fit sines there"; reason = "Gain and phase come from one fit method on the PC, the same for both channels, and can be tested on the host with synthetic waveforms."; removedOption = "Scope built-in measurement (:MEASure VAMPlitude and phase)"; }
            }
            attribute minCycles : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "N of the sampling rule (FRA-ACQ-09): the smallest number of stimulus cycles one record must hold. Value not set."; }
            }
            attribute minPointsPerCycle : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "P of the sampling rule (FRA-ACQ-09): the smallest number of sample points per stimulus cycle. Value not set."; }
            }
            attribute scpiContract : String[0..1] {
                @OpenDecision { decider = "owner"; question = ":MEASure and :WAVeform command contracts: confirm from the programmer's guide."; }
            }
            attribute inputAmplitudeFloor : ElectricPotentialDifferenceValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Input amplitude floor (peak): below it vinAmpl is too small for a ratio and the point is invalid (FRA-ANA-06). Value not set."; }
            }
            attribute fitResidualLimit : Real[0..1] {
                @OpenDecision { decider = "owner"; question = "Largest relative fit residual still accepted as valid (FRA-ANA-07). Value not set."; }
            }
            attribute triggerSetting : String[0..1] {
                @OpenDecision { decider = "owner"; question = "Trigger source and trigger level for the single acquisition of both channels (FRA-ACQ-07): not modelled yet. The time base and record length follow the sampling rule (FRA-ACQ-09), not a separate setting."; }
            }
            item skewTable : SkewCorrection[0..*];
            attribute skewInterpolation : String[0..1] {
                @OpenDecision { decider = "owner"; question = "How a frequency between two stored SkewCorrection frequencies is corrected (nearest stored point, or interpolation): not decided."; }
            }
        }
        part def ResultStore {
            port ingest : ~PointPort;
            port feed : PointPort;
            doc /* Holds the points of the current sweep. ClearResults runs at the start of every new sweep; SnapshotResults returns a copy for export and the plot, in any state (FRA-EXP-06), so a partial curve can still be exported after a link error. */
            item points : MeasurementPoint[0..*];
        }
        part def BodePlotView {
            doc /* Gain (dB) and phase (degrees) against log frequency, updated per point. Phase is unwrapped for display only (FRA-UI-02); invalid points are not drawn; clipped points are drawn with a warning mark. */
            port feed : ~PointPort;
        }
        part def CsvExporter {
            doc /* Column order of the CSV: frequency, gainDb, phaseDeg, vinAmpl, voutAmpl, clipped, valid (FRA-EXP-02). The layout is the data item layout (FRA-EXP-03). */
            port feed : ~PointPort;
            port req : ~ExportPort;
            item layout : CsvLayout {
                @Decision { decider = "keeper (owner may change)"; decidedAt = "2026-12-22 15:10 UTC+8"; choice = "CSV layout: header row with units, comma delimiter, point decimal mark, UTF-8 without byte order mark, CRLF line ending, empty cells for an invalid point, no overwrite without confirmation"; reason = "A fixed text layout lets other tools read the file; CRLF suits the Windows target; the values are the keeper default and carry no measured quantity."; removedOption = "Locale-dependent separators"; }
            }
        }

        // GUI events that are also commands (ControlPort.command): the mapping is the table on SweepCommand.
        attribute def ExportRequested;
        attribute def ConfigureRequested;
        attribute def AppExitRequested;

        action def OpenLink {
            doc /* Entry action of connecting: send OpenRequest (host address, TCP port, connect timeout from SweepConfig) through ctl. The outcome comes once, as a link event (connected or failed), not from OpenReply. The connect timeout is the OpenRequest timeout only (SweepEngine.connectTimeout); expiry arrives as the link event failed. */
            in request : OpenRequest;
        }
        action def CloseLink {
            doc /* Entry action of idle: send CloseRequest (orderly on user disconnect, not orderly after a link error). A close while an open is in flight cancels the open. A no-op when no session is open. */
            in request : CloseRequest;
        }
        action def SetFrequency {
            doc /* Set the sine frequency of the WaveGen and read back the actual (rounded) frequency; the fit uses the actual frequency. */
            in frequency : FrequencyValue;
            out actual : FrequencyValue;
            out result : CommandResult;
        }
        action def AcquirePoint {
            doc /* One request to the ScopeAcquisition gives one averaged point (the acquisition loops the averages). */
            in request : AcquireRequest;
            out point : MeasurementPoint;
            out result : AcquireResult;
        }
        action def FitSine {
            doc /* Least-squares 3-parameter sine fit at known frequency on one record. A pure function of the record (host-testable). */
            in record : WaveformRecord;
            in frequency : FrequencyValue;
            out amplitude : ElectricPotentialDifferenceValue;
            out phaseRad : Real;
            out residual : Real;
        }
        action def ClearResults {
            doc /* Remove the points of the previous sweep from the ResultStore. Entry action of sweeping. */
        }
        action def StorePoint {
            doc /* Append the point to the ResultStore. */
            in point : MeasurementPoint;
        }
        action def PublishPoint {
            doc /* Send the point on pts to the plot and the exporter, and update SweepStatus (pointIndex, pointCount). */
            in point : MeasurementPoint;
        }
        action def SnapshotResults {
            doc /* Copy of the stored points for export and the plot. Allowed in any state. */
            out points : MeasurementPoint[0..*];
        }
        action def CheckStart {
            doc /* Start check, run on StartSweep in ready and complete: SweepConfig range rules (FRA-SWP-06), instrument limits (FRA-SWP-07), limits unset and stimulus against the limits (FRA-SWP-14). A refusal leaves the state unchanged and sets SweepStatus.startRefusal and lastFault = startRefused. The sampling rule is checked per point in the acquisition (FRA-ACQ-09), not here. */
            in config : SweepConfig;
            out result : StartRefusal[0..1];
        }
        action def ExportResultCsv {
            doc /* Write a snapshot as CSV in the CsvLayout to request.path. Refuses with an ExportOutcome; never overwrites an existing file unless request.overwriteConfirmed. */
            in request : ExportRequest;
            out result : ExportOutcome;
        }
        action def CompareToRcCurve {
            doc /* Self-check: compare the stored points with RcExpectedGain and RcExpectedPhase computed from the measured R and C (FRA-CHK-01, FRA-CHK-02); notChecked while a tolerance or a measured value is unset. */
            in measuredR : ResistanceValue;
            in measuredC : CapacitanceValue;
            in toleranceDb : Real;
            in tolerancePhaseDeg : Real;
            out result : SelfCheckResult;
        }
        part def RcSelfCheck {
            doc /* Software owner of the RC self-check (FRA-CHK-04): reads the points of a sweep of the RC reference DUT from the result store and reports pass or fail. The operator starts it from the main window after a sweep. */
            port feed : ~PointPort;
            attribute toleranceDb : Real[0..1] {
                @OpenDecision { decider = "owner"; question = "Gain tolerance in dB of the self-check: not decided (same open value as FRA-CHK-01 tolerance)."; }
            }
            attribute tolerancePhaseDeg : Real[0..1] {
                @OpenDecision { decider = "owner"; question = "Phase tolerance in degrees of the self-check: not decided (same open value as FRA-CHK-02 tolerance)."; }
            }
            @Decision { decider = "keeper (owner may change)"; decidedAt = "2026-12-22 15:10 UTC+8"; choice = "The RC self-check is a function of the application (part RcSelfCheck), not a manual reading of the plot"; reason = "A written pass or fail is repeatable and can be tested on the host with synthetic points; the owner reads the result, not the plot."; removedOption = "Manual comparison by the operator"; }
        }

        action def SetOutput {
            doc /* Set the WaveGen output on or off through the WaveGen control. The result says whether the command was applied. A result of linkDead or timedOut for an off command sets SweepStatus.outputStateUnknown. Switching the output on is done by the engine when the first point of a sweep starts (state settingFrequency), never by the GUI. */
            in on : Boolean;
            out result : SetOutputResult;
        }
        action def SafeOff {
            doc /* The one output-off action of the system. The sweep engine owns it; the GUI only shows the effect. Rules: sent through the worker queue (single socket owner), ahead of any queued command; an in-flight command is not abandoned, the wait is bounded by commandTimeout; the off command itself carries suppressTimeoutEvent, so its timeout gives the result timedOut, sets outputStateUnknown, and raises no CommandTimedOut and no re-entry of an exit action (FRA-SAFE-07); skipped when the link was never opened (a failed connect sends nothing and leaves outputStateUnknown unchanged); skipped when the output is already known off, so each exit sends at most one command; best effort on a dead link, bounded by safeStopTime (FRA-SAFE-08). */
            out result : SetOutputResult;
        }

        part def MainWindow {
            doc /* Desktop GUI on the PC: sweep settings, connect, start, stop, plot, export. It runs on the GUI thread only: it never does instrument I/O and never blocks on the worker; it posts SweepCommand items to the worker queue through ctl and draws the SweepStatus and MeasurementPoint events it drains on its own timer (FRA-UI-03, Decision on SweepEngine). */
            attribute responseBound : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Largest time the GUI thread may stay unresponsive (FRA-UI-03): value not set."; }
            }
            port ctl : ~ControlPort;
            port exportReq : ExportPort;
            ref state sweepControl : SweepEngine::SweepStates;
            attribute displayState : GuiDisplayState {
                doc /* What the user sees. It follows the sweep controller (SweepEngine::SweepStates) and adds no second state machine and no action: the output-off action (SafeOff) is the sweep engine's alone. Mapping: disconnected = controller idle or failed (a new connect works from both, a failed controller accepts ConnectRequested, so no reset is needed; requestReset is only the explicit reset); connecting = connecting; idle = ready; sweeping = sweeping; done = complete. Every controller event shows through this mapping; ExportRequested, ConfigureRequested and AppExitRequested are the GUI's own events: export is possible in disconnected, idle and done (FRA-EXP-05), ConfigureRequested takes done back to idle, and AppExitRequested leaves for disconnected. AcquisitionFailed, Clipped and samplingRefused change no display state: the sweep continues and the GUI shows a warning (FRA-ACQ-05, FRA-ACQ-06, FRA-ACQ-09). While the controller reports outputStateUnknown the GUI shows "output state unknown" (FRA-SAFE-07). A Paused state is not modelled (OpenDecision SweepEngine.pausedStateWanted). */
            }
        }

        part def CliFrontEnd {
            doc /* Headless command-line front end for scripted and AI-agent control. It is a client of the same worker interface as MainWindow: it posts SweepCommand items and a SweepConfig to the SweepEngine through ctl, drains SweepStatus and MeasurementPoint events, and does no instrument I/O itself. It runs the same SweepEngine, worker, InstrumentLink and result store as the GUI; there is no second engine, and the GUI is not needed (FRA-CLI-01). Commands: identify, sweep, selfCheck, exportResults, status (CliCommand, FRA-CLI-02), started by the subcommand cli followed by the command name, for example fra.exe cli sweep (FRA-CLI-09). Output: one JSON result object on stdout (CliResult), optional one JSON line per point, human logs on stderr (FRA-CLI-04); the process ends with a documented exit code (CliExitCode, FRA-CLI-05); it never prompts (FRA-CLI-06). Abort (SIGINT or a stop request) sets the same abort flag as the GUI Stop (FRA-CLI-07). It ships in the single exe (FRA-CLI-09). */
            port ctl : ~ControlPort;
            port exportReq : ExportPort;
            port feed : ~PointPort;
            attribute commandName : String[0..1] = "cli" {
                @Decision { decider = "owner"; decidedAt = "2026-12-24"; choice = "The CLI is started from the single exe by the subcommand cli followed by the command name (for example fra.exe cli sweep); the command names are identify, sweep, selfCheck, exportResults and status (CliCommand)"; reason = "Owner decision 2026-12-24: one exe holds the GUI and the CLI (FRA-CLI-09), and a subcommand names the command in the same call."; removedOption = "A flag to start the CLI"; }
            }
            attribute settingsFileFormat : String[0..1] = "JSON" {
                @Decision { decider = "owner"; decidedAt = "2026-12-24"; choice = "The settings file is a JSON file that holds the sweep settings (FRA-CLI-03)"; reason = "Owner decision 2026-12-24."; removedOption = "Other settings file formats"; }
            }
            attribute exitCodeValues : String[0..1] {
                @OpenDecision { decider = "owner"; question = "The number of each exit code (CliExitCode, six distinct values, FRA-CLI-05), and the exit code of a selfCheck run that reports fail or notChecked (the six outcomes do not cover it; the result is in CliResult.selfCheckResult): not decided."; }
            }
            attribute progressLines : String[0..1] {
                @OpenDecision { decider = "owner"; question = "How the per-point JSON lines are switched on (option name) and where they go (stdout lines before the result object, or a separate stream): not decided (FRA-CLI-04)."; }
            }
        }

        enum def DeliveryForm { windowsInstaller; singleExe; }
        part def PcSoftwarePackage {
            doc /* The deliverable of the PC software (GUI, command-line interface, sweep engine, instrument link) as it reaches a Windows PC: one portable exe that holds both the GUI and the CLI (FRA-CLI-09). */
            attribute deliveryForm : DeliveryForm[0..1] = DeliveryForm::singleExe {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 15:48 UTC+8"; choice = "Single portable exe"; reason = "Owner card pick D-FORM: copy one file and run it, nothing to install."; removedOption = "Windows installer"; }
            }
            attribute minWindowsVersion : String[0..1] = "Windows 11" {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 15:48 UTC+8"; choice = "Windows 11 only"; reason = "Owner card pick D-WINVER: one supported Windows version to test on."; removedOption = "Older Windows versions"; }
            }
            attribute guiToolkit : String[0..1] = "PySide6 with pyqtgraph" {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 15:48 UTC+8"; choice = "GUI built with PySide6, plots drawn with pyqtgraph"; reason = "Owner card pick D-GUI: a desktop toolkit with a fast live plot."; removedOption = "Other GUI toolkits"; }
            }
        }

        enum def SweepResponse { goToFailedState; stopAndOutputOff; retryPoint; reportOnly; stayAndRefuse; }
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
        attribute def AcquisitionFailed;
        attribute def Clipped;
        attribute def FrequencySet;
        attribute def SettleElapsed;
        attribute def PointAcquired;
        attribute def PointStored;
        attribute def CommandTimedOut;
        attribute def PointTimedOut;
        attribute def RetryLimitReached;

        action def SweepPointPlan {
            doc /* The point loop of a sweep (FRA-SWP-12, FRA-SWP-13), run by the state sweeping. Frequencies: calc SweepFrequency for i = 0 .. N-1 (N = calc SweepFrequencyCount), stop appended if below. Per point, in this order: SetFrequency (read back the actual frequency), SetOutput(on) if the output is off, wait settleTime (state settling), AcquirePoint (one request, the acquisition takes the averages and fits, FitSine), StorePoint, PublishPoint, then the next point or SweepFinished. A retry (AcquisitionFailed) repeats only AcquirePoint, inside sweeping, keeps the output on and does not run the exit action of sweeping. The abort flag is checked before every point and between SCPI commands. */
            in config : SweepConfig;
            action setFrequency : SetFrequency;
            action outputOn : SetOutput;
            action acquire : AcquirePoint;
            action store : StorePoint;
            action publish : PublishPoint;
            first start then setFrequency;
            first setFrequency then outputOn;
            first outputOn then acquire;
            first acquire then store;
            first store then publish;
            first publish then done;
        }

        part def SweepEngine {
            doc /* Sweep controller. It opens the session through link, reads link events from linkEvents, sets the WaveGen through wg and acquires through acq. It runs in the measurement worker (Decision below), together with the link, the WaveGen control and the acquisition. Its clients are the GUI and the CLI, through the same ctl port. */
            @Decision { decider = "keeper (owner may change)"; decidedAt = "2026-12-22 15:10 UTC+8"; choice = "One measurement worker owns the instrument socket (InstrumentLink) and the SweepEngine. The GUI (MainWindow) and the command-line interface (CliFrontEnd) are both front ends of that one worker and do no instrument I/O themselves: each posts SweepCommand items to the worker queue and receives SweepStatus and MeasurementPoint items as events, and the GUI thread never blocks. Stop (GUI) or SIGINT (CLI) sets an abort flag that the worker checks between SCPI commands and before each point. The off command goes through the same worker (single socket owner); an in-flight command is not abandoned, and the wait is bounded by the command timeout."; reason = "Stop must work while a settle wait or an SCPI exchange is in flight, the GUI must stay responsive during a sweep, and one owner of the socket needs no lock or reply matching. The safe-stop bound then covers at most the in-flight command timeout plus the timeout of the off command itself (safeStopTime stays an OpenDecision)."; removedOption = "Sweep on the GUI thread (the GUI blocks for settle and averages); an off command that overtakes the in-flight command on a second connection"; }
            @Decision { decider = "owner (t50s1)"; decidedAt = "2026-12-22 UTC+8"; choice = "The command input of the worker (ControlPort.command, the WorkerFacade post operation) accepts a SweepCommand or a SweepConfig. A sweep setup is its own message, separate from start: start does not carry a setup."; reason = "A setup and a start are two different user actions in the GUI and the CLI; one message type for each keeps start free of setup values."; removedOption = "A start command that carries the setup"; }
            @Decision { decider = "keeper (owner may change)"; decidedAt = "2026-12-22 UTC+8"; choice = "Semantics of the worker interface (WorkerFacade). (1) The host address and TCP port reach the worker only inside a SweepConfig posted before connect; identify posts a SweepConfig with host and port, then requestConnect. (2) The status and point event streams stay readable after shutdown: items already produced can be drained, including the last SweepStatus with outputStateUnknown. (3) shutdown returns a result that says whether the worker ended within its wait (joined or timed out); a timed-out shutdown is reported, and outputStateUnknown in the last status stays the signal for the output. (4) A SweepConfig posted while a sweep runs is refused (FRA-SWP-15); start uses the last accepted SweepConfig (FRA-SWP-16)."; reason = "The CLI and the GUI are clients of one worker: they need one place that carries the host and port, they must read the final output state after the worker ended (exit codes safeStopFailed and aborted), and a join timeout must not be silent."; removedOption = "Host and port on the connect command; events dropped at shutdown; a shutdown that returns nothing"; }
            action ioPlan : SweepPointPlan;
            port ctl : ControlPort;
            port wg : ~WaveGenPort;
            port acq : ~AcquirePort;
            port pts : PointPort;
            port link : ~LinkControl;
            port linkEvents : ~LinkEventPort;
            attribute connectTimeout : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Connect timeout in s: the one value, carried in OpenRequest.timeout; expiry arrives as ConnectFailed (link event failed) from the link."; }
            }
            attribute pointBudget : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Per-point watchdog budget in s (M6): settle time + averages x record time + margin; the margin and the record time are not set. On expiry the engine raises PointTimedOut."; }
            }
            attribute safeStopTime : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Safe-stop time bound in s (M6): the WaveGen off command must be sent within this time of the trigger (stop, error, disconnect or timeout); value not set."; }
            }
            attribute maxRetries : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "How many times one point is retried after AcquisitionFailed before RetryLimitReached is raised (M4): value not set."; }
            }
            attribute pausedStateWanted : Boolean[0..1] {
                @OpenDecision { decider = "owner"; question = "Is a paused state needed in v0.1?"; }
            }
            attribute unknownEvent : String = "ignore";
            doc /* Fail table (M4): one row per fault. It is reference documentation for the transitions below, not a second source: the host test VerifyFaultResponse checks the transitions against it. outputOffFirst is true for each fault that ends a sweep (the off command is sent before anything else, best effort on a dead link). Three faults do not end the sweep or change the state: acquisitionFailed retries the point inside sweeping with the output on (owner: retry keeps the output on; it goes off only after retryLimitReached), up to maxRetries, then raises retryLimitReached; clipping flags the point and goes on; samplingRefused (the sampling rule of FRA-ACQ-09 cannot be met at that frequency) refuses the point, reports it and goes on. startRefused is a refusal at StartSweep: the state stays as it is, nothing was switched on, so no off command is sent (stayAndRefuse). A failed connect (connectFailed) sends no off command: nothing was opened and nothing was switched on. */
            attribute failTable {
                attribute startRefusedRow : SweepFailureMode { attribute :>> fault = SweepFault::startRefused; attribute :>> response = SweepResponse::stayAndRefuse; attribute :>> outputOffFirst = false; }
                attribute connectFailedRow : SweepFailureMode { attribute :>> fault = SweepFault::connectFailed; attribute :>> response = SweepResponse::goToFailedState; attribute :>> outputOffFirst = false; }
                attribute linkErrorRow : SweepFailureMode { attribute :>> fault = SweepFault::linkError; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
                attribute instrumentDisconnectedRow : SweepFailureMode { attribute :>> fault = SweepFault::instrumentDisconnected; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
                attribute acquisitionFailedRow : SweepFailureMode { attribute :>> fault = SweepFault::acquisitionFailed; attribute :>> response = SweepResponse::retryPoint; attribute :>> outputOffFirst = false; }
                attribute clippingRow : SweepFailureMode { attribute :>> fault = SweepFault::clipping; attribute :>> response = SweepResponse::reportOnly; attribute :>> outputOffFirst = false; }
                attribute samplingRefusedRow : SweepFailureMode { attribute :>> fault = SweepFault::samplingRefused; attribute :>> response = SweepResponse::reportOnly; attribute :>> outputOffFirst = false; }
                attribute retryLimitReachedRow : SweepFailureMode { attribute :>> fault = SweepFault::retryLimitReached; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
                attribute commandTimeoutRow : SweepFailureMode { attribute :>> fault = SweepFault::commandTimeout; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
                attribute pointTimeoutRow : SweepFailureMode { attribute :>> fault = SweepFault::pointTimeout; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
            }
            state def SweepStates {
                doc /* Events: ConnectRequested, Connected, ConnectFailed, StartSweep, SweepFinished, StopRequested, DisconnectRequested, LinkError, InstrumentDisconnected, ResetRequested, ConfigureRequested, AppExitRequested, AcquisitionFailed, Clipped, CommandTimedOut, PointTimedOut, RetryLimitReached, and the internal point events FrequencySet, SettleElapsed, PointAcquired, PointStored. Commands map to events through the one table on SweepCommand. What an unlisted event does: an event with no row in the current state is ignored and the state does not change (unknownEvent = "ignore"). This is safe only because every event that must stop a sweep has a row in sweeping, and the disconnect and link-loss events (DisconnectRequested, LinkError, InstrumentDisconnected, CommandTimedOut, AppExitRequested) have a row in every state. Output off, one action: the exit action of ready, sweeping and complete is SafeOff (see action def SafeOff for the rules: one send per exit, skipped when known off or when the link never opened). Failed has no entry action: the exit of the state that fails already sent the off command. A failed controller accepts ConnectRequested (retry after a failed connect, typo in the address) and ResetRequested. Retry and clip handling are inside sweeping (sub-states settingFrequency, settling, acquiring, storing): AcquisitionFailed and Clipped move between sub-states and never leave sweeping, so the exit action does not run and the output stays on. StartSweep in ready and complete first runs CheckStart; a refusal stays in the state. Timers: the link arms the command timer and is the only producer of CommandTimedOut (FRA-LINK-06); the engine arms a point timer per point (pointBudget, raised as PointTimedOut); the values are OpenDecisions. */
                entry; then idle;
                state idle {
                    entry action closeLink : CloseLink;
                }
                state connecting {
                    entry action openLink : OpenLink;
                }
                state ready {
                    doc /* Linked, output known off. */
                    exit action outputOffOnLeave : SafeOff;
                }
                state sweeping {
                    doc /* Runs SweepPointPlan: the output goes on in settingFrequency of the first point and stays on for retries; it goes off in the exit action. */
                    entry action clearStore : ClearResults;
                    exit action outputOff : SafeOff;
                    entry; then settingFrequency;
                    state settingFrequency {
                        entry action setFrequency : SetFrequency;
                        entry action outputOn : SetOutput;
                    }
                    state settling;
                    state acquiring {
                        entry action acquire : AcquirePoint;
                    }
                    state storing {
                        entry action store : StorePoint;
                        entry action publish : PublishPoint;
                    }
                    transition first settingFrequency accept FrequencySet then settling;
                    transition first settling accept SettleElapsed then acquiring;
                    transition first acquiring accept PointAcquired then storing;
                    transition first acquiring accept AcquisitionFailed then acquiring;
                    transition first acquiring accept Clipped then storing;
                    transition first storing accept PointStored then settingFrequency;
                }
                state complete {
                    exit action outputOff : SafeOff;
                }
                state failed {
                    doc /* Waiting for a new connect or a reset. */
                }
                transition first idle accept ConnectRequested then connecting;
                transition first idle accept DisconnectRequested then idle;
                transition first idle accept LinkError then idle;
                transition first idle accept InstrumentDisconnected then idle;
                transition first idle accept CommandTimedOut then idle;
                transition first idle accept AppExitRequested then idle;
                transition first connecting accept Connected then ready;
                transition first connecting accept ConnectFailed then failed;
                transition first connecting accept DisconnectRequested then idle;
                transition first connecting accept StopRequested then idle;
                transition first connecting accept LinkError then failed;
                transition first connecting accept InstrumentDisconnected then failed;
                transition first connecting accept CommandTimedOut then failed;
                transition first connecting accept AppExitRequested then idle;
                transition first ready accept StartSweep then sweeping;
                transition first ready accept StopRequested then ready;
                transition first ready accept DisconnectRequested then idle;
                transition first ready accept LinkError then failed;
                transition first ready accept InstrumentDisconnected then failed;
                transition first ready accept CommandTimedOut then failed;
                transition first ready accept AppExitRequested then idle;
                transition first sweeping accept SweepFinished then complete;
                transition first sweeping accept StopRequested then ready;
                transition first sweeping accept DisconnectRequested then idle;
                transition first sweeping accept LinkError then failed;
                transition first sweeping accept InstrumentDisconnected then failed;
                transition first sweeping accept CommandTimedOut then failed;
                transition first sweeping accept PointTimedOut then failed;
                transition first sweeping accept RetryLimitReached then failed;
                transition first sweeping accept AppExitRequested then idle;
                transition first complete accept StartSweep then sweeping;
                transition first complete accept ConfigureRequested then ready;
                transition first complete accept DisconnectRequested then idle;
                transition first complete accept LinkError then failed;
                transition first complete accept InstrumentDisconnected then failed;
                transition first complete accept CommandTimedOut then failed;
                transition first complete accept AppExitRequested then idle;
                transition first failed accept ConnectRequested then connecting;
                transition first failed accept ResetRequested then idle;
                transition first failed accept DisconnectRequested then idle;
                transition first failed accept AppExitRequested then idle;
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
            doc /* Built-in WaveGen of the DSO-X 2014A. The Keysight 2000 X-Series data sheet (5990-6618) describes a 20 MHz function generator (sine, square, ramp, pulse, DC, noise) enabled by the DSOX2WAVEGEN option. The frequency, amplitude and source impedance limits below are from the Keysight InfiniiVision 2000 X-Series Oscilloscopes Programmer's Guide, document 9018-06893 (commands :WGEN:FUNCtion and :WGEN:OUTPut:LOAD), each with its own @Source. The amplitude is peak-to-peak (Vpp) and depends on the output load setting (50 ohm or high impedance): amplitudeMin and amplitudeMax hold for a 50 ohm load, amplitudeMinHighZ and amplitudeMaxHighZ for an open-circuit (high impedance) load. */
            @Source { kind = SourceKind::datasheet; pointer = "https://www.keysight.com/us/en/assets/7018-02733/data-sheets/5990-6618.pdf (WaveGen section, 20 MHz function generator, option DSOX2WAVEGEN)"; }
            port genOut : AnalogPort;
            attribute installed : Boolean[0..1] {
                @OpenDecision { decider = "owner"; question = "Is the WaveGen option licensed on the owner's unit? Confirm on the unit."; }
            }
            attribute sineFrequencyMin : FrequencyValue[0..1] = 0.1 [Hz] {
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, InfiniiVision 2000 X-Series Programmer's Guide, :WGEN:FUNCtion, sine: 'The frequency can be adjusted from 100 mHz to 20 MHz.' (minimum 100 mHz = 0.1 Hz)"; }
            }
            attribute sineFrequencyMax : FrequencyValue[0..1] = 20000000 [Hz] {
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, InfiniiVision 2000 X-Series Programmer's Guide, :WGEN:FUNCtion, sine: 'The frequency can be adjusted from 100 mHz to 20 MHz.' (maximum 20 MHz); consistent with the 20 MHz function generator of data sheet 5990-6618"; }
            }
            attribute amplitudeMin : ElectricPotentialDifferenceValue[0..1] = 0.010 [V] {
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, :WGEN:FUNCtion: 'into 50 ohm, can be adjusted from 10 mVpp to 2.5 Vpp (or from 20 mVpp to 5 Vpp into an open-circuit load)' (minimum 10 mVpp into 50 ohm)"; }
            }
            attribute amplitudeMax : ElectricPotentialDifferenceValue[0..1] = 2.5 [V] {
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, :WGEN:FUNCtion: 'into 50 ohm, can be adjusted from 10 mVpp to 2.5 Vpp (or from 20 mVpp to 5 Vpp into an open-circuit load)' (maximum 2.5 Vpp into 50 ohm)"; }
            }
            attribute amplitudeMinHighZ : ElectricPotentialDifferenceValue[0..1] = 0.020 [V] {
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, :WGEN:FUNCtion: '(or from 20 mVpp to 5 Vpp into an open-circuit load)' (minimum 20 mVpp open circuit)"; }
            }
            attribute amplitudeMaxHighZ : ElectricPotentialDifferenceValue[0..1] = 5 [V] {
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, :WGEN:FUNCtion: '(or from 20 mVpp to 5 Vpp into an open-circuit load)' (maximum 5 Vpp open circuit)"; }
            }
            attribute sourceImpedance : ResistanceValue[0..1] = 50 [ohm] {
                doc /* Source (output) impedance of the WaveGen: 50 ohm. It decides the voltage at the DUT input (calc VoltageAtDutInput, DividerRatio) used by FRA-SWP-14. */
                @Source { kind = SourceKind::programmersGuide; pointer = "Keysight 9018-06893, :WGEN:OUTPut:LOAD: 'The output impedance of the Gen Out BNC is fixed at 50 ohms.'"; }
            }
            attribute outputLoadSetting : OutputLoad[0..1] {
                @OpenDecision { decider = "owner"; question = "Output load setting used on the owner's bench (50 ohm or high impedance): not decided. The DUT input impedance decides what the DUT sees."; }
            }
        }

        part def DsoX2014A :> HardwareItem {
            @Source { kind = SourceKind::productPage; pointer = "https://www.keysight.com/us/en/product/DSOX2014A (100 MHz, 4 analog channels, 2 GSa/s, 8 bit)"; }
            attribute :>> maturity = Maturity::built;
            attribute :>> revision = "DSOX2014A, firmware version not recorded";
            attribute bandwidth : FrequencyValue = 100000000 [Hz];
            attribute analogChannels : Natural = 4;
            attribute sampleRateMax : Natural = 2000000000;
            doc /* sampleRateMax is in samples per second. bandwidth, analogChannels and sampleRateMax come from the product page cited above (@Source). */
            attribute memoryDepth : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "Sample memory depth: confirm from a Keysight source. It bounds the record length of the sampling rule (FRA-ACQ-09)."; }
            }
            attribute lanOnThisUnit : Boolean[0..1] {
                @OpenDecision { decider = "owner"; question = "Keysight fact sheet lists LAN as optional on the 2000 X-Series; confirm LAN on the owner's unit."; }
            }
            attribute lanProtocol : LanProtocol[0..1] = LanProtocol::rawSocket {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 14:25 UTC+8"; choice = "Raw SCPI socket"; reason = "PC to DSO is a raw TCP socket carrying SCPI."; removedOption = "VXI-11"; }
            }
            attribute tcpPort : Natural[0..1] = 5025 {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 15:48 UTC+8"; choice = "Default TCP port 5025 for the raw SCPI socket, confirmed on hardware (a DSO-X 2014A answered *IDN? on port 5025 and a through check passed)"; reason = "Owner card pick D-PORT; same default as InstrumentLink.tcpPort, confirmed on hardware."; removedOption = "No default port"; }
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
                @OpenDecision { decider = "owner"; question = "Maximum safe input voltage (peak) of the DUT: undefined until the DUT is named. Used by FRA-SWP-14."; }
            }
            attribute inputImpedance : ResistanceValue[0..1] {
                @OpenDecision { decider = "owner"; question = "DUT input impedance: undefined."; }
            }
            attribute outputImpedance : ResistanceValue[0..1] {
                @OpenDecision { decider = "owner"; question = "DUT output impedance: undefined."; }
            }
        }

        part def RcLowPassDut :> TwoPortDut {
            doc /* Reference DUT for self-check: first-order RC low-pass. R and C are example-only nominal values, not a real part. The self-check uses the measured R and C (FRA-CHK-01, FRA-CHK-02), because part tolerances move fc. */
            attribute r : ResistanceValue = 1000 [ohm];
            attribute c : CapacitanceValue = 0.0000001 [F];
            attribute fc : FrequencyValue = RcCornerFrequency(r, c);
            attribute measuredR : ResistanceValue[0..1] {
                @Source { kind = SourceKind::measurement; pointer = "LCR meter reading of the resistor fitted on the bench; not taken yet"; }
                @OpenDecision { decider = "owner"; question = "Measured R of the fitted resistor (LCR meter): value not taken yet."; }
            }
            attribute measuredC : CapacitanceValue[0..1] {
                @Source { kind = SourceKind::measurement; pointer = "LCR meter reading of the capacitor fitted on the bench; not taken yet"; }
                @OpenDecision { decider = "owner"; question = "Measured C of the fitted capacitor (LCR meter): value not taken yet."; }
            }
        }

        part def PcHost :> HardwareItem {
            doc /* Host computer running the FRA software, with the GUI and the command-line interface. Ethernet (LAN, TCP/IP, raw socket carrying SCPI; host address and TCP port) is the v0.1 link; USB is out of scope for v0.1. */
            attribute :>> maturity = Maturity::specified;
            port lan : EthernetPort;
            part softwarePackage : Software::PcSoftwarePackage;
            part instrumentLink : Software::InstrumentLink;
            part waveGenControl : Software::WaveGenControl;
            part scopeAcquisition : Software::ScopeAcquisition;
            part sweepEngine : Software::SweepEngine;
            part resultStore : Software::ResultStore;
            part bodePlotView : Software::BodePlotView;
            part csvExporter : Software::CsvExporter;
            part mainWindow : Software::MainWindow;
            part cliFrontEnd : Software::CliFrontEnd;
            part selfCheck : Software::RcSelfCheck;
            bind lan = instrumentLink.lan;
            connect waveGenControl.link to instrumentLink.svc;
            connect scopeAcquisition.link to instrumentLink.svc;
            connect sweepEngine.link to instrumentLink.ctl;
            connect sweepEngine.linkEvents to instrumentLink.events;
            connect sweepEngine.wg to waveGenControl.ctl;
            connect sweepEngine.acq to scopeAcquisition.acq;
            connect sweepEngine.pts to resultStore.ingest;
            connect resultStore.feed to bodePlotView.feed;
            connect resultStore.feed to csvExporter.feed;
            connect resultStore.feed to selfCheck.feed;
            connect mainWindow.ctl to sweepEngine.ctl;
            connect mainWindow.exportReq to csvExporter.req;
            connect cliFrontEnd.ctl to sweepEngine.ctl;
            connect cliFrontEnd.exportReq to csvExporter.req;
            connect resultStore.feed to cliFrontEnd.feed;
        }
    }

    package Bench {
        private import Common::*;
        private import Hardware::*;
        part def BenchConfiguration {
            doc /* Bench configuration: PC, DSO-X 2014A with WaveGen, DUT, and the operator. The probe ratio is a per-channel setting (SweepConfig.inputProbe and outputProbe, x1 or x10; FRA-ACQ-10); probe and cable loading of the DUT is not modelled. */
            attribute probeLoading : String[0..1] {
                @OpenDecision { decider = "owner"; question = "Loading effect of the probes and cables on the DUT (scope input impedance and cable capacitance, not cited here): not modelled yet. The probe ratio itself is a setting (ProbeRatio)."; }
            }
            part operator : Operator {
                doc /* The person at the PC who connects, configures, runs and stops the sweep and reads the result. */
            }
            part pc : PcHost {
                doc /* The PC that runs the FRA software and controls the scope and its WaveGen over Ethernet. */
            }
            part dso : DsoX2014A {
                doc /* The Keysight DSO-X 2014A: WaveGen stimulus source and two measuring channels on the DUT input and output. */
            }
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
        private import Bench::*;

        // Leaf requirements. One claim each; shall text in the first doc, reason in the second.
        // System level
        requirement def MeasureResponse {
            attribute requirementId = "FRA-SYS-01";
            subject b : BenchConfiguration;
            doc /* The bench shall measure the frequency response (gain and phase) of a two-port DUT. */
            doc /* Why: this is the purpose of the bench. */
        }
        requirement def PresentBode {
            attribute requirementId = "FRA-SYS-02";
            subject b : BenchConfiguration;
            doc /* The bench shall present the measured frequency response as a Bode plot. */
            doc /* Why: the user reads gain and phase against frequency. */
        }
        requirement def OperateFromPc {
            attribute requirementId = "FRA-SYS-03";
            subject p : PcHost;
            doc /* The PC shall operate the DSO-X 2014A over Ethernet. */
            doc /* Why: Ethernet is the v0.1 link; USB is out of scope. */
        }
        requirement def SafeInstrumentState {
            attribute requirementId = "FRA-SYS-04";
            subject p : PcHost;
            doc /* The PC shall leave the DSO-X 2014A in a safe state when a sweep ends for any reason. */
            doc /* Why: a stuck stimulus can overdrive the DUT; the safe state is detailed in the Safety branch. */
        }
        // Stimulus
        requirement def SineOutput {
            attribute requirementId = "FRA-STIM-01";
            subject g : WaveGen;
            doc /* The WaveGen shall output a sine wave. */
            doc /* Why: gain and phase need a sine excitation. The sine frequency and amplitude ranges of this unit are WaveGen.sineFrequencyMin/Max and amplitudeMin/Max (Keysight 9018-06893); whether the option is installed is open. */
        }
        requirement def StimulusAmplitude {
            attribute requirementId = "FRA-STIM-02";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall set the sine amplitude as peak-to-peak (Vpp) at the output load setting, the sine offset, and the output load (50 ohm or high impedance) to the values given by the user. */
            doc /* Why: gain and phase need a known excitation level. The instrument SCPI amplitude is peak-to-peak while the sine fit gives the peak, a factor of 2; the load setting changes the level at the DUT by a factor of 2; the offset keeps the DUT input in its working range. The load used on the bench is open (WaveGen.outputLoadSetting). Merged from FRA-STIM-03, FRA-STIM-04 and FRA-STIM-05. */
        }
        // Sweep
        requirement def LogSpacing {
            attribute requirementId = "FRA-SWP-01";
            subject s : SweepEngine;
            doc /* The sweep engine shall space the sweep frequencies logarithmically. */
            doc /* Why: a Bode plot is read on a log frequency axis. */
        }
        requirement def SweepRange {
            attribute requirementId = "FRA-SWP-02";
            subject s : SweepEngine;
            doc /* The sweep engine shall sweep from the start frequency to the stop frequency given by the user. */
            doc /* Why: the user needs coverage of the DUT band. */
        }
        requirement def PointsPerDecade {
            attribute requirementId = "FRA-SWP-03";
            subject s : SweepEngine;
            doc /* The sweep engine shall use the number of points per decade given by the user. */
            doc /* Why: the user chooses the density of the curve. */
        }
        requirement def SettleTime {
            attribute requirementId = "FRA-SWP-04";
            subject s : SweepEngine;
            doc /* The sweep engine shall wait the settle time given by the user at each point before it acquires. */
            doc /* Why: the DUT needs time to reach steady state. */
        }
        requirement def Averaging {
            attribute requirementId = "FRA-SWP-05";
            subject s : SweepEngine;
            doc /* The sweep engine shall request, at each point, the number of averages given by the user in one acquisition request; the acquisition loops the averages, averages the complex phasors before it computes gain and phase, and returns one averaged point; it shall not average gain in dB or phase in degrees. */
            doc /* Why: averaging lowers the measurement noise. One owner (the acquisition) averages, on complex phasors: phases of +179 and -179 degrees average to 0 degrees when averaged directly, but the true mean is 180 degrees. Merged from FRA-ANA-04. */
        }
        requirement def SettingsRangeCheck {
            attribute requirementId = "FRA-SWP-06";
            subject s : SweepEngine;
            doc /* The sweep engine shall refuse to start a sweep whose settings break the range rules of SweepConfig (start below stop, points per decade and averages at least 1, settle time not negative, input and output channel different). */
            doc /* Why: a bad setting must not reach the instrument. A setting that is not set is unchecked. The refusal sets lastFault = startRefused (fail table row startRefusedRow). */
        }
        requirement def InstrumentRangeCheck {
            attribute requirementId = "FRA-SWP-07";
            subject s : SweepEngine;
            attribute startFrequency : FrequencyValue;
            attribute stopFrequency : FrequencyValue;
            attribute waveGenSineMin : FrequencyValue[0..1];
            attribute waveGenSineMax : FrequencyValue[0..1];
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute analogChannels : Natural;
            doc /* The sweep engine shall refuse to start a sweep whose start frequency is below the WaveGen sine minimum, whose stop frequency is above the WaveGen sine maximum, or whose channel number is above the number of analog channels. */
            doc /* Why: the instrument cannot do it. The limits come from the data item InstrumentLimits in SweepConfig (the user supplies them, from WaveGen.sineFrequencyMin and sineFrequencyMax; the software has no query for them). While a limit is unset, its test is unchecked, not passed. The refusal sets lastFault = startRefused. */
            require constraint { startFrequency >= waveGenSineMin and stopFrequency <= waveGenSineMax and inputChannel <= analogChannels and outputChannel <= analogChannels }
        }
        requirement def PointWatchdog {
            attribute requirementId = "FRA-SWP-08";
            subject s : SweepEngine;
            doc /* The sweep engine shall end a sweep with a fault when one point takes longer than the per-point budget. */
            doc /* Why: a scope that stops answering must not leave the output on and the sweep hanging. The budget value is open (SweepEngine.pointBudget). */
        }
        requirement def FaultResponse {
            attribute requirementId = "FRA-SWP-09";
            subject s : SweepEngine;
            doc /* The sweep engine shall respond to each fault as set in its fail table. */
            doc /* Why: a coder must not invent the response to a fault. The retry bound is open (SweepEngine.maxRetries). */
        }
        // Acquisition
        requirement def InputChannel {
            attribute requirementId = "FRA-ACQ-01";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall measure the DUT input on the input channel and the DUT output on the output channel chosen by the user. */
            doc /* Why: the DUT nodes are probed on different channels per bench. Merged from FRA-ACQ-02. */
        }
        requirement def AutoVerticalScale {
            attribute requirementId = "FRA-ACQ-03";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall adjust the vertical scale of each used channel so the signal is not clipped. */
            doc /* Why: clipping corrupts amplitude and phase. */
        }
        requirement def WaveformTransfer {
            attribute requirementId = "FRA-ACQ-04";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall transfer a waveform record of each used channel to the PC. */
            doc /* Why: gain and phase are computed on the PC from the records (Decision on ScopeAcquisition.measurementMethod). The record length and time base follow the sampling rule (FRA-ACQ-09). */
        }
        requirement def AcquisitionFailedReport {
            attribute requirementId = "FRA-ACQ-05";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall report a failed acquisition as the fault acquisitionFailed. A record that contains a hole code (byte 0 in BYTE format, 0x0000 in WORD format) is a failed acquisition: it is reported as acquisitionFailed, so the sweep engine retries the point up to maxRetries and then raises retryLimitReached, and it is never reported as clipped. */
            doc /* Why: the sweep engine applies its fail table to the fault (retry up to a bound). A hole is a place where no data was acquired (Programmer's Guide p.737), so the record is not one finished acquisition and has no valid voltage. */
        }
        requirement def ClippingReport {
            attribute requirementId = "FRA-ACQ-06";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall report a clipped record as the fault clipped. A sample is clipped when its code is 0x01 (clipped low) or 0xFF (clipped high) in BYTE format, or 0x0100 (clipped low) or 0xFF00 (clipped high) in WORD format (Programmer's Guide p.737). Only these exact codes count: there is no margin near the rails. */
            doc /* Why: a clipped record gives wrong amplitude and phase; the point is flagged. */
        }
        requirement def SingleAcquisition {
            attribute requirementId = "FRA-ACQ-07";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall take the input record and the output record of every averaged acquisition of a point from one acquisition (same trigger and time base). */
            doc /* Why: the phase between the channels is valid only for records of one acquisition; two separate reads in RUN mode give unrelated phases. */
        }
        // Analysis
        requirement def SineFit {
            attribute requirementId = "FRA-ANA-01";
            subject a : ScopeAcquisition;
            doc /* The PC shall fit a sine at the stimulus frequency to each waveform record. */
            doc /* Why: one fit method for both channels gives comparable amplitude and phase. */
        }
        requirement def GainDb {
            attribute requirementId = "FRA-ANA-02";
            subject a : ScopeAcquisition;
            doc /* The PC shall compute the gain in dB as 20*log10(Aout/Ain) for every frequency point. */
            doc /* Why: gain in dB is the Bode magnitude quantity. */
        }
        // Link
        requirement def PcRawSocket {
            attribute requirementId = "FRA-LINK-02";
            subject l : InstrumentLink;
            doc /* The instrument link shall exchange SCPI with the oscilloscope over a raw TCP socket on the PC Ethernet port, and the DSO-X 2014A shall accept SCPI over a raw TCP socket on its Ethernet port. */
            doc /* Why: owner Decision on DsoX2014A.lanProtocol. LAN on the owner's unit is still open. Merged from FRA-LINK-01. */
        }
        requirement def ConnectToHost {
            attribute requirementId = "FRA-LINK-03";
            subject l : InstrumentLink;
            doc /* The instrument link shall connect to the oscilloscope at the host address and TCP port given by the user. After a successful open, before the first command, the link shall send *CLS to clear the status and the error queue. The read of the error queue after the safe-off command is kept (FRA-CHK-09). */
            doc /* Why: Ethernet is the v0.1 link; USB is out of scope. The TCP port value is open. */
        }
        requirement def ConnectTimeout {
            attribute requirementId = "FRA-LINK-04";
            subject l : InstrumentLink;
            doc /* The instrument link shall report a failed connection when no connection is made within the connect timeout. */
            doc /* Why: the user must not wait forever on a wrong address. The timeout value is open (SweepEngine.connectTimeout). */
        }
        requirement def LinkErrorReport {
            attribute requirementId = "FRA-LINK-05";
            subject l : InstrumentLink;
            doc /* The instrument link shall report each SCPI or link error to its caller. */
            doc /* Why: the sweep engine needs the fault to stop safely. */
        }
        requirement def CommandTimeout {
            attribute requirementId = "FRA-LINK-06";
            subject l : InstrumentLink;
            doc /* The instrument link shall raise the link event timedOut (CommandTimedOut) when a command gets no reply within the per-command timeout, except for the safe-off command. */
            doc /* Why: a scope that stops replying must not leave the sweep waiting for the OS socket. The link is the only producer of this event. The value is open (InstrumentLink.commandTimeout). */
        }
        requirement def LinkEventReport {
            attribute requirementId = "FRA-LINK-07";
            subject l : InstrumentLink;
            doc /* The instrument link shall report to the sweep engine each of the events connected, failed, error, lost and timedOut on its link event port. */
            doc /* Why: these events drive the sweep controller; without a producer the state machine cannot leave connecting or failed. */
        }
        // UI
        requirement def GuiOnPc {
            attribute requirementId = "FRA-UI-01";
            subject m : MainWindow;
            doc /* The main window shall provide a desktop GUI on the PC to control the sweep. */
            doc /* Why: the user sets, starts and stops a sweep without a script. */
        }
        requirement def LivePlot {
            attribute requirementId = "FRA-UI-02";
            subject p : BodePlotView;
            doc /* The plot view shall update the Bode plot after each measured point, with the phase unwrapped for display only (multiples of 360 degrees added so that consecutive displayed points differ by at most 180 degrees); stored and exported phase stays wrapped. */
            doc /* Why: the user watches progress and aborts early on a bad setup; a wrapped phase draws a false vertical jump, while the stored value stays one unambiguous number. Merged from FRA-UI-05. */
        }
        requirement def StopAlwaysAvailable {
            attribute requirementId = "FRA-UI-03";
            subject m : MainWindow;
            doc /* The main window shall keep a Stop control available to the user for as long as a sweep is running, shall not block on instrument I/O (it posts commands to the worker queue and draws status and point events), and shall stay responsive within the response bound while a sweep runs. */
            doc /* Why: the user must be able to end a sweep at any point; Stop then switches the WaveGen output off (FRA-SAFE-01); Stop and the plot need a live GUI during settle and averages. The bound is open (MainWindow.responseBound). Merged from FRA-UI-04. */
        }
        // Export
        requirement def CsvFile {
            attribute requirementId = "FRA-EXP-01";
            subject e : CsvExporter;
            doc /* The exporter shall write the measured points to a CSV file. */
            doc /* Why: results are analysed outside the tool. */
        }
        requirement def CsvColumns {
            attribute requirementId = "FRA-EXP-02";
            subject e : CsvExporter;
            doc /* The exporter shall write the CSV columns in the order frequency, gainDb, phaseDeg, vinAmpl, voutAmpl, clipped, valid. */
            doc /* Why: a fixed column order lets other tools read the file. */
        }
        // Safety
        requirement def OutputOffOnStop {
            attribute requirementId = "FRA-SAFE-01";
            subject s : SweepEngine;
            attribute stopRequested : Boolean;
            attribute linkFaulted : Boolean;
            attribute instrumentGone : Boolean;
            attribute userDisconnected : Boolean;
            attribute waveGenOutputOn : Boolean;
            doc /* The sweep engine shall switch the WaveGen output off when, during a sweep, the user stops the sweep, a link error occurs, the instrument disconnects, or the user disconnects. */
            doc /* Why: a stuck stimulus can overdrive the DUT; a trigger without a row would leave the sweep and the output running. On a dead link the off command is sent best effort (FRA-SAFE-07). Merged from FRA-SAFE-02, FRA-SAFE-03 and FRA-SAFE-06. */
            assume constraint { stopRequested or linkFaulted or instrumentGone or userDisconnected }
            require constraint { waveGenOutputOn == false }
        }
        requirement def OutputOffOnConnect {
            attribute requirementId = "FRA-SAFE-04";
            subject s : SweepEngine;
            doc /* The sweep engine shall switch the WaveGen output off when it connects to the instrument, before any sweep. */
            doc /* Why: an earlier session may have left the output on. */
        }
        requirement def OutputOffOnAppExit {
            attribute requirementId = "FRA-SAFE-05";
            subject s : SweepEngine;
            doc /* The sweep engine shall switch the WaveGen output off when the PC software is closed. */
            doc /* Why: closing the window must not leave a stimulus on the DUT. A crash cannot run this; off-on-connect (FRA-SAFE-04) covers the next session. */
        }
        requirement def OutputUnknownReport {
            attribute requirementId = "FRA-SAFE-07";
            subject s : SweepEngine;
            doc /* The sweep engine shall report "output state unknown" to the user when the off command could not be delivered; when the safe-off command itself times out, it shall set outputStateUnknown and shall not raise CommandTimedOut or re-enter an exit action. */
            doc /* Why: on a dead link the off command is sent best effort and may not arrive; the user must go and check the instrument. A timeout of the command that is part of leaving a state must not start leaving that state again. Merged from FRA-SAFE-09. */
        }
        requirement def SafeStopBound {
            attribute requirementId = "FRA-SAFE-08";
            subject s : SweepEngine;
            doc /* The sweep engine shall send the WaveGen off command within the safe-stop time of the trigger (stop, error, disconnect or timeout). */
            doc /* Why: the output must not stay on for an unbounded time. The bound value is open (SweepEngine.safeStopTime). */
        }
        // SelfCheck
        requirement def RcGainMatches {
            attribute requirementId = "FRA-CHK-01";
            subject c : RcSelfCheck;
            attribute f : FrequencyValue;
            attribute measuredR : ResistanceValue;
            attribute measuredC : CapacitanceValue;
            attribute fcMeasured : FrequencyValue = Calcs::RcCornerFrequency(measuredR, measuredC);
            attribute expectedGain : Real = Calcs::RcExpectedGain(f, fcMeasured);
            attribute measuredGainDb : Real;
            attribute measuredGain : Real = 10 ** (measuredGainDb / 20);
            attribute tolerance : Real[0..1] {
                @Common::OpenDecision { decider = "owner"; question = "Tolerance in dB for measured versus expected gain of the RC reference DUT, with the measured R and C: not decided."; }
            }
            doc /* The measured gain of the RC reference DUT shall match the expected gain 1/sqrt(1+(f/fc)^2), with fc from the measured R and C (not the nominal values), within the tolerance in dB. */
            doc /* Why: self-check of the whole measurement chain. The expected gain is linear; the test is |20*log10(measured/expected)| <= tolerance, written without log10. Part tolerances move the corner frequency and the stop-band gain, so the nominal curve would make the check undecidable; the measured values are open (RcLowPassDut.measuredR, measuredC). Merged from FRA-CHK-03. */
            require constraint { measuredGain <= expectedGain * 10 ** (tolerance / 20) and measuredGain * 10 ** (tolerance / 20) >= expectedGain }
        }
        requirement def RcPhaseMatches {
            attribute requirementId = "FRA-CHK-02";
            subject c : RcSelfCheck;
            attribute f : FrequencyValue;
            attribute measuredR : ResistanceValue;
            attribute measuredC : CapacitanceValue;
            attribute fcMeasured : FrequencyValue = Calcs::RcCornerFrequency(measuredR, measuredC);
            attribute expectedPhaseDeg : Real = Calcs::RcExpectedPhase(f, fcMeasured) * 180 / 3.14159265358979;
            attribute measuredPhaseDeg : Real;
            attribute tolerance : Real[0..1] {
                @Common::OpenDecision { decider = "owner"; question = "Tolerance in degrees for measured versus expected phase of the RC reference DUT, with the measured R and C: not decided."; }
            }
            doc /* The measured phase of the RC reference DUT shall match the expected phase -arctan(f/fc), converted from radians to degrees (times 180 / pi), within the tolerance in degrees. */
            doc /* Why: self-check of the whole measurement chain. RcExpectedPhase is in radians, the measured phase in degrees. */
            require constraint { measuredPhaseDeg - expectedPhaseDeg <= tolerance and expectedPhaseDeg - measuredPhaseDeg <= tolerance }
        }
        // Deploy
        requirement def RunsOnWindows {
            attribute requirementId = "FRA-DEPLOY-01";
            subject p : PcHost;
            doc /* The PC software shall run on Windows. */
            doc /* Why: the owner's target PC runs Windows. Windows 11 only (Decision on PcSoftwarePackage.minWindowsVersion). */
        }
        requirement def WindowsInstaller {
            attribute requirementId = "FRA-DEPLOY-02";
            subject k : PcSoftwarePackage;
            doc /* The PC software shall be delivered as a single portable, self-contained exe file that holds both the GUI and the command-line interface. */
            doc /* Why: owner card pick D-FORM: copy one file and run it (Decision on PcSoftwarePackage.deliveryForm). */
        }
        requirement def NoRuntimeInstall {
            attribute requirementId = "FRA-DEPLOY-04";
            subject k : PcSoftwarePackage;
            doc /* The PC software shall run on a target PC without a separate Python or other language-runtime install. */
            doc /* Why: the user installs or copies one deliverable and runs it. */
        }

        requirement def AbortBetweenCommands {
            attribute requirementId = "FRA-SWP-10";
            subject s : SweepEngine;
            doc /* The sweep engine shall check the abort flag that Stop sets between SCPI commands and before each point, and end the sweep with the output off when it is set. */
            doc /* Why: Stop must work while a settle wait or an SCPI exchange is in flight, without the GUI thread touching the socket (Decision on SweepEngine). */
        }
        requirement def ReconnectAfterFailure {
            attribute requirementId = "FRA-SWP-11";
            subject s : SweepEngine;
            doc /* After a failed connect the sweep engine shall accept a new connect request and try the connection again. */
            doc /* Why: the usual failure is a typo in the address; the user must be able to correct it and connect again without restarting the program. */
        }
        requirement def ConfigWhileRunning {
            attribute requirementId = "FRA-SWP-15";
            subject s : SweepEngine;
            doc /* A SweepConfig posted while a sweep runs shall be refused with an error event (a LinkEvent with kind error and a detail giving the reason), and the running sweep shall stay unchanged. Status: PROPOSED (owner approval needed). */
            doc /* Why: changing range, amplitude or channels in mid-sweep would mix two setups in one result. */
        }
        requirement def StartUsesLastConfig {
            attribute requirementId = "FRA-SWP-16";
            subject s : SweepEngine;
            doc /* A start with no new setup shall use the last accepted SweepConfig, and shall be refused with an error event (a LinkEvent with kind error and a detail giving the reason) if no SweepConfig was ever accepted. Status: PROPOSED (owner approval needed). */
            doc /* Why: setup and start are separate messages (Decision on SweepEngine); a start without any setup has nothing to run. */
        }
        requirement def WorkerHostPortViaConfig {
            attribute requirementId = "FRA-SWP-17";
            subject s : SweepEngine;
            doc /* The host address and TCP port of the instrument shall reach the worker only through SweepConfig.hostAddress and SweepConfig.tcpPort, posted before the connect request; a connect request with no accepted SweepConfig shall be refused with an error event (a LinkEvent with kind error and a detail giving the reason). Status: PROPOSED (owner approval needed). */
            doc /* Why: connect carries no address (Decision on SweepEngine); the CLI identify command posts a SweepConfig with host and port, then connect. */
        }
        requirement def EventsDrainAfterShutdown {
            attribute requirementId = "FRA-SWP-18";
            subject s : SweepEngine;
            doc /* After shutdown the status and point events that the worker produced shall stay available to be drained, including the last SweepStatus with outputStateUnknown. Status: PROPOSED (owner approval needed). */
            doc /* Why: the front end needs the final output state to choose its exit code (safeStopFailed, aborted) and to tell the user. */
        }
        requirement def ShutdownReturnsResult {
            attribute requirementId = "FRA-SWP-19";
            subject s : SweepEngine;
            doc /* The shutdown request shall return a result that tells whether the worker ended within the wait or the wait timed out. Status: PROPOSED (owner approval needed). */
            doc /* Why: a join timeout must not be silent; outputStateUnknown in the last status stays the signal for the output. The wait value is open (SweepEngine.safeStopTime). */
        }
        requirement def SetupSettingsPersisted {
            attribute requirementId = "FRA-SWP-20";
            subject s : SweepEngine;
            doc /* The persisted settings shall hold the sweep setup values and the probe ratio of each channel, under the names of the SweepConfig attributes: startFrequency, stopFrequency, pointsPerDecade, amplitude, offset, outputLoad, inputChannel, outputChannel, inputProbe, outputProbe, settleTime, averages, autoScale; every one of them unset until given, except the probe ratios (x1). Status: PROPOSED (owner approval needed). */
            doc /* Why: the GUI saves the probe ratio per channel and the CLI reads every other value from the same settings. Only the names are fixed here; the settings file of the CLI is a JSON file (CliFrontEnd.settingsFileFormat), and the open values of the instrument limits stay unset. */
        }
        requirement def WaveGenReadBack {
            attribute requirementId = "FRA-STIM-08";
            subject w : WaveGenControl;
            doc /* After each frequency setting the WaveGen control shall return the frequency the WaveGen actually set in OutputReply.actualFrequency; the sweep engine shall pass it in AcquireRequest.actualFrequency, so that WaveformRecord.actualFrequency and MeasurementPoint.actualFrequency hold it. Status: PROPOSED (owner approval needed). */
            doc /* Why: the WaveGen rounds the set frequency (FRA-SWP-13); the sine fit and the result need the frequency actually applied, not the requested one. */
        }
        requirement def ScpiReplyTextOrBlock {
            attribute requirementId = "FRA-LINK-09";
            subject l : InstrumentLink;
            doc /* A reply to an SCPI command shall carry either text or a binary waveform block (IEEE 488.2 definite-length block), never both; for a block the reply holds the bytes without the block header. Status: PROPOSED (owner approval needed). */
            doc /* Why: the waveform transfer returns a binary block; every consumer must read it the same way, not invent its own decoding (FRA-ACQ-03). */
        }
        requirement def ProbeRatioDefault {
            attribute requirementId = "FRA-ACQ-11";
            subject a : ScopeAcquisition;
            doc /* The probe ratio of each channel shall be x1 when the user has not set it, for the input and the output channel separately. Status: PROPOSED (owner approval needed). */
            doc /* Why: a missing setting must not stop a sweep or scale a channel by a guessed factor (FRA-ACQ-10). */
        }
        requirement def AcquireModeSetup {
            attribute requirementId = "FRA-ACQ-12";
            subject a : ScopeAcquisition;
            doc /* Before acquiring, the acquisition shall set the scope acquire type to NORMal (:ACQuire:TYPE NORMal, Programmer's Guide p.215) and the waveform data to unsigned (:WAVeform:UNSigned ON, p.755), in BYTE format, so that the codes 0x00, 0x01 and 0xFF mean hole, clipped low and clipped high (FRA-ACQ-05, FRA-ACQ-06). The acquisition shall never use the scope acquire types AVERage or HRESolution: averaging stays on the PC (FRA-SWP-05). */
            doc /* Why: owner decision 2026-12-24. The special codes of p.737 hold only for unsigned data, and a scope-side average could hide a partly clipped sample and would put holes where no data came. */
        }
        requirement def ScopeProbeHold {
            attribute requirementId = "FRA-ACQ-13";
            subject a : ScopeAcquisition;
            doc /* After a successful link open and after any reset (*RST, ResetRequested or a reconnect), before the first acquisition, the acquisition shall set the scope's own probe ratio to 1 on both channels it uses (:CHANnel<n>:PROBe 1, Programmer's Guide p.248), so that the probe ratio is applied once, in software (FRA-ACQ-10). */
            doc /* Why: owner decision 2026-12-24. A scope left at another probe setting would scale each reading a second time, once by the scope and once by the software; holding the scope at 1 avoids that double scaling. */
        }
        requirement def FrequencyList {
            attribute requirementId = "FRA-SWP-12";
            subject s : SweepEngine;
            doc /* The sweep engine shall build the frequency list f_i = start * 10 ** (i / pointsPerDecade) for i = 0 .. N-1 with N = floor(pointsPerDecade * log10(stop / start)) + 1, and append the stop frequency as the last point when f_(N-1) is below it (calc SweepFrequency, SweepFrequencyCount). */
            doc /* Why: a coder must not invent the point list; the sweep always ends at the stop frequency the user gave. The rule is the keeper default; the owner may change it. */
        }
        requirement def PointOrder {
            attribute requirementId = "FRA-SWP-13";
            subject s : SweepEngine;
            doc /* For each frequency the sweep engine shall, in this order, set the frequency and read back the actual frequency, switch the output on if it is off, wait the settle time, request one acquisition, store the point and publish the point; a retry of the acquisition keeps the output on and repeats only the acquisition. */
            doc /* Why: the order decides the validity of each point; retry that switches the output off would restart the DUT settling in mid-sweep (owner: retry keeps the output on; off only after RetryLimitReached). */
        }
        requirement def LimitsRefuseWhenUnset {
            attribute requirementId = "FRA-SWP-14";
            subject s : SweepEngine;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute waveGenAmplitudeMin : ElectricPotentialDifferenceValue[0..1];
            attribute waveGenAmplitudeMax : ElectricPotentialDifferenceValue[0..1];
            attribute dutMaxInput : ElectricPotentialDifferenceValue[0..1];
            attribute dividerRatio : Real;
            attribute peakPositiveOpen : ElectricPotentialDifferenceValue;
            attribute peakNegativeOpen : ElectricPotentialDifferenceValue;
            doc /* The sweep engine shall refuse to start a sweep with the refusal refusedLimitsUnset when the WaveGen amplitude maximum or the DUT maximum input voltage is unset in InstrumentLimits, and with the refusal refusedStimulusLimit when the stimulus amplitude (Vpp) is outside the WaveGen amplitude range, or its peak level at the DUT input is above the DUT maximum input voltage. */
            doc /* Why: unset must not mean unchecked for the checks that protect the DUT; the values are open decisions (TwoPortDut.maxInputVoltage) or limits the user supplies from WaveGen.amplitudeMin/Max (or the HighZ pair, by the chosen load). The peak level at the DUT input is the open-circuit peak level (peakPositiveOpen = offset + amplitude / 2 and peakNegativeOpen = amplitude / 2 - offset, each times 2 when the output load setting is 50 ohm, because that setting assumes a 50 ohm load) times dividerRatio. dividerRatio is calc DividerRatio(Zin, Zsource) = Zin / (Zsource + Zin) when both impedances are set (WaveGen.sourceImpedance = 50 ohm, TwoPortDut.inputImpedance open) and 1 when either is unset (conservative: Vdut = Vopen); the measured gain and phase are not biased by the divider. Merged from FRA-STIM-06 and FRA-STIM-07. */
            require constraint { amplitude >= waveGenAmplitudeMin and amplitude <= waveGenAmplitudeMax and peakPositiveOpen * dividerRatio <= dutMaxInput and peakNegativeOpen * dividerRatio <= dutMaxInput }
        }
        requirement def ClippedFlag {
            attribute requirementId = "FRA-ACQ-08";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall return a clipped point with MeasurementPoint.clipped set, and the point is kept, shown with a warning and exported with its clipped column set. */
            doc /* Why: the GUI warning and the CSV need a field to read; the point is not dropped silently. */
        }
        requirement def PhasorRatio {
            attribute requirementId = "FRA-ANA-05";
            subject a : ScopeAcquisition;
            attribute phaseDeg : Real;
            doc /* The PC shall compute the transfer H = Vout / Vin as the ratio of the averaged complex phasors, the gain as 20*log10(|H|) and the phase as atan2(Im H, Re H) converted to degrees, wrapped to (-180, 180] (an exact -180 is reported as +180). */
            doc /* Why: atan2 of the phasor ratio gives the phase without a separate wrap step, and a phase difference near the wrap point stays correct; a wrapped phase gives one unambiguous value per point. Merged from FRA-ANA-03. */
            require constraint { phaseDeg > -180 and phaseDeg <= 180 }
        }
        requirement def InputAmplitudeFloor {
            attribute requirementId = "FRA-ANA-06";
            subject a : ScopeAcquisition;
            doc /* The PC shall mark a point invalid (valid = false) and not compute gain and phase when the input amplitude vinAmpl is below the input amplitude floor. */
            doc /* Why: a ratio with a vanishing denominator is noise, not a measurement. The floor value is open (ScopeAcquisition.inputAmplitudeFloor); the usable dynamic range of the 8 bit scope is UNKNOWN until measured. */
        }
        requirement def FitQuality {
            attribute requirementId = "FRA-ANA-07";
            subject a : ScopeAcquisition;
            doc /* The PC shall report the fit residual of each point in MeasurementPoint.fitResidual and mark the point invalid when the residual is above the residual limit. */
            doc /* Why: a poor fit (noise, wrong frequency, distortion) must not appear on the plot as a valid point. The limit is open (ScopeAcquisition.fitResidualLimit). */
        }
        requirement def LinkSingleOwner {
            attribute requirementId = "FRA-LINK-08";
            subject l : InstrumentLink;
            doc /* The instrument link shall be used by one measurement worker only, which owns the socket and serialises the commands of the session; other threads reach it through the sweep engine command queue. */
            doc /* Why: one owner needs no lock and no reply matching on the single raw socket (Decision on SweepEngine). */
        }
        requirement def CsvLayoutFixed {
            attribute requirementId = "FRA-EXP-03";
            subject e : CsvExporter;
            doc /* The exporter shall write the CSV in the layout of the data item CsvLayout: header row with units (frequency_Hz, gain_dB, phase_deg in degrees, positive when the output leads the input, vin_V, vout_V), comma delimiter, point decimal mark, UTF-8 without byte order mark, CRLF line ending, empty cells for an invalid point. */
            doc /* Why: a fixed text layout lets other tools read the file; the layout is the keeper default and the owner may change it. */
        }
        requirement def CsvRefusals {
            attribute requirementId = "FRA-EXP-04";
            subject e : CsvExporter;
            doc /* The exporter shall refuse an export with an ExportOutcome (no points, path invalid, write failed, file exists) and shall not overwrite an existing file unless the request confirms it. */
            doc /* Why: a silent overwrite or a silent failure loses a measurement. */
        }
        requirement def ExportPartial {
            attribute requirementId = "FRA-EXP-05";
            subject m : MainWindow;
            doc /* The main window shall allow an export of the stored points in the states disconnected, idle and done, so a partial curve can be exported after a link error. */
            doc /* Why: a long sweep that ends in a link error must not lose its points. */
        }
        requirement def StoreClearOnStart {
            attribute requirementId = "FRA-EXP-06";
            subject r : ResultStore;
            doc /* The result store shall be cleared at the start of every new sweep, and shall return a snapshot copy of its points for the plot and the exporter in any state. */
            doc /* Why: a second sweep must not mix with the first; export and plot must not depend on a running sweep or on feed order. Merged from FRA-EXP-07. */
        }
        requirement def SelfCheckOwner {
            attribute requirementId = "FRA-CHK-04";
            subject c : RcSelfCheck;
            doc /* The RC self-check part shall compare the stored points of a sweep of the RC reference DUT with the expected curve from the measured R and C and report pass, fail or notChecked. */
            doc /* Why: the check needs a software owner, a result and a repeatable test; notChecked while a tolerance or a measured value is unset (all open decisions). */
        }
        // Sampling, probes and channel skew (fra-audit-03 F1, F8, F4)
        requirement def SamplingRule {
            attribute requirementId = "FRA-ACQ-09";
            subject a : ScopeAcquisition;
            attribute nSamples : Natural;
            attribute f : FrequencyValue;
            attribute fs : FrequencyValue;
            attribute minCycles : Natural[0..1];
            attribute minPointsPerCycle : Natural[0..1];
            attribute cycles : Real = Calcs::CyclesPerRecord(nSamples, f, fs);
            attribute pointsPerCycle : Real = Calcs::PointsPerCycle(f, fs);
            doc /* The acquisition shall choose the time base (sample rate fs) and the record length (nSamples) of each point from its frequency f so that the record holds at least N cycles (cycles = nSamples * f / fs) with at least P points per cycle (pointsPerCycle = fs / f), and shall otherwise refuse the point with the typed refusal samplingRefused (the sweep goes on, fail table row samplingRefusedRow). */
            doc /* Why: the sine fit is valid only with enough cycles and enough points per cycle, so one rule replaces separate record length, points per period, time base and memory depth slots (ScopeAcquisition.minCycles = N and minPointsPerCycle = P, both open, owner; the record length is bounded by DsoX2014A.memoryDepth, open, and the sample rate by sampleRateMax). */
            require constraint { cycles >= minCycles and pointsPerCycle >= minPointsPerCycle }
        }
        requirement def ProbeRatioScaling {
            attribute requirementId = "FRA-ACQ-10";
            subject a : ScopeAcquisition;
            attribute vinScope : ElectricPotentialDifferenceValue;
            attribute voutScope : ElectricPotentialDifferenceValue;
            attribute inputFactor : Real;
            attribute outputFactor : Real;
            attribute vinAmpl : ElectricPotentialDifferenceValue;
            attribute voutAmpl : ElectricPotentialDifferenceValue;
            doc /* The acquisition shall scale each channel's amplitude by that channel's own probe ratio (inputFactor = 1 for x1 and 10 for x10, from AcquireRequest.inputProbe; outputFactor likewise from outputProbe), vinAmpl = vinScope * inputFactor and voutAmpl = voutScope * outputFactor, and shall never use one shared ratio for both channels. The scope's own probe setting is held at 1 on both channels, so the ratio is applied once, in software (FRA-ACQ-13). */
            doc /* Why: gain = voutAmpl / vinAmpl cancels the probe ratio only when the two ratios are equal; with x1 on one channel and x10 on the other, a shared ratio gives a gain error of 20 dB. Probe and cable loading of the DUT stays open (BenchConfiguration.probeLoading). */
            require constraint { vinAmpl == vinScope * inputFactor and voutAmpl == voutScope * outputFactor }
        }
        requirement def ChannelSkewCorrection {
            attribute requirementId = "FRA-ANA-08";
            subject a : ScopeAcquisition;
            attribute rawGainDb : Real;
            attribute rawPhaseDeg : Real;
            attribute correctionGainDb : Real;
            attribute correctionPhaseDeg : Real;
            attribute gainDb : Real;
            attribute phaseDeg : Real;
            doc /* The PC shall subtract the stored per-frequency channel correction (gain in dB and phase in degrees, ScopeAcquisition.skewTable, taken in the through-connection reference run of FRA-CHK-05) from every raw result at that frequency, and wrap the corrected phase to (-180, 180]. */
            doc /* Why: the two scope channels have a time offset dt (UNKNOWN until measured) that adds a phase error of 360 * f * dt degrees at frequency f (derived), growing with f; example only: dt = 1 ns gives 0.036 degrees at 100 kHz and 3.6 degrees at 10 MHz. How a frequency between stored points is corrected is open (ScopeAcquisition.skewInterpolation). */
            require constraint { gainDb == rawGainDb - correctionGainDb and phaseDeg == rawPhaseDeg - correctionPhaseDeg }
        }
        requirement def ThroughReference {
            attribute requirementId = "FRA-CHK-05";
            subject a : ScopeAcquisition;
            attribute gainDbReading : Real;
            attribute phaseDegReading : Real;
            attribute toleranceDb : Real[0..1] {
                @Common::OpenDecision { decider = "owner"; question = "Acceptance tolerance in dB of the through-connection reading around 0 dB: not decided."; }
            }
            attribute tolerancePhaseDeg : Real[0..1] {
                @Common::OpenDecision { decider = "owner"; question = "Acceptance tolerance in degrees of the through-connection reading around 0 degrees: not decided."; }
            }
            doc /* The bench shall provide a through-connection reference run, with CH1 and CH2 on the same node and the same probe ratio on both, that reads about 0 dB and 0 degrees at every sweep frequency within the tolerance, and shall store the reading of each frequency as the channel correction that FRA-ANA-08 subtracts. */
            doc /* Why: a run with no DUT between the channels shows the gain mismatch and the skew of the measurement chain alone (phase error 360 * f * dt degrees, derived); both tolerances are open (owner). */
            require constraint { gainDbReading <= toleranceDb and 0 - gainDbReading <= toleranceDb and phaseDegReading <= tolerancePhaseDeg and 0 - phaseDegReading <= tolerancePhaseDeg }
        }

        // Bench through-check tool, outside the app (fra-v07-bench-check)
        requirement def BenchToolStandalone {
            attribute requirementId = "FRA-CHK-06";
            subject b : BenchConfiguration;
            attribute tcpPort : Natural = 5025;
            attribute amplitude : ElectricPotentialDifferenceValue[0..1] = 1 [V];
            doc /* The bench shall have a standalone command-line through-check script, separate from the PC application: it does not use or change the WorkerFacade or the SweepEngine, and it is not part of the app's worker, CLI or GUI. It shall take the scope host, an optional local source address to bind, the TCP port (default 5025), the amplitude in Vpp (default 1 Vpp) and a list of frequencies. */
            doc /* Why: a quick check of the link, the WaveGen and the two channels on the bench, with no app build. Conflict note: FRA-LINK-08 and the Decision on SweepEngine say one worker owns the socket; this tool opens its own session, so it is explicitly outside the app and shall be run only while the app holds no session to the same instrument. */
        }
        requirement def BenchToolMeasure {
            attribute requirementId = "FRA-CHK-07";
            subject b : BenchConfiguration;
            attribute phaseDeg : Real;
            doc /* The bench tool shall set the WaveGen to a sine at the output load highImpedance (High-Z) and, for each frequency of the list, digitise CH1 (input, Ain) and CH2 (output, Aout), fit a sine to both records on the PC (the decision of FRA-ANA-01) and report per point the gain dB = 20*log10(Aout / Ain) and the phase wrapped to (-180, 180] (an exact -180 is reported as +180), as FRA-ANA-05. */
            doc /* Why: the same sine-fit and wrap rules as the app, so a bench reading and an app reading of the same connection agree. */
            require constraint { phaseDeg > -180 and phaseDeg <= 180 }
        }
        requirement def BenchToolThrough {
            attribute requirementId = "FRA-CHK-08";
            subject b : BenchConfiguration;
            attribute gainDbReading : Real;
            attribute phaseDegReading : Real;
            attribute toleranceDb : Real = 0.1 {
                @Common::OpenDecision { decider = "owner"; question = "Provisional default 0.1 dB for the bench tool through check: to be confirmed or changed."; }
            }
            attribute tolerancePhaseDeg : Real = 0.5 {
                @Common::OpenDecision { decider = "owner"; question = "Provisional default 0.5 degrees for the bench tool through check: to be confirmed or changed."; }
            }
            doc /* For a through connection (DUT = wire, CH1 and CH2 on the same node) the bench tool shall report pass when the gain and the phase of every frequency point are within the gain tolerance (provisional default 0.1 dB) and the phase tolerance (provisional default 0.5 degrees) of 0 dB and 0 degrees, and fail otherwise. */
            doc /* Why: a wire must read 0 dB and 0 degrees; the two tolerances are proposed defaults, marked provisional, and are separate from the open tolerances of FRA-CHK-05. */
            require constraint { gainDbReading <= toleranceDb and 0 - gainDbReading <= toleranceDb and phaseDegReading <= tolerancePhaseDeg and 0 - phaseDegReading <= tolerancePhaseDeg }
        }
        requirement def BenchToolSafeOff {
            attribute requirementId = "FRA-CHK-09";
            subject b : BenchConfiguration;
            doc /* The bench tool shall always switch the WaveGen output off at the end of a run, including after an error and after an interrupt, and shall report the scope's error queue. The off command is confirmed before the socket closes (FRA-CHK-12). */
            doc /* Why: an output left on can damage a DUT; the error queue shows a refused setting that a good-looking reading may hide. */
        }
        requirement def BenchToolClipGuard {
            attribute requirementId = "FRA-CHK-10";
            subject b : BenchConfiguration;
            attribute minLsbCount : Natural = 8 {
                @Common::OpenDecision { decider = "owner"; question = "Provisional minimum fitted amplitude of 8 LSB of the 8-bit sample for a valid bench tool record: to be confirmed or changed."; }
            }
            doc /* The bench tool shall treat a record as invalid when any sample is a hole (byte 0) or a clipped sample (byte 1, clipped low, or byte 255, clipped high; Programmer's Guide p.737), or when the fitted amplitude is below the minimum count of LSBs (provisional 8 LSB). Only these exact codes count: there is no margin near the rails. An invalid record makes its point an error: the tool reports that point as an error with the reason hole, clipped or too small, checked in that order, and the check cannot report pass while any point is an error. A hole is not a clip: it marks a record that is not one finished acquisition, and the point never passes. */
            doc /* Why: a clipped or tiny record still fits a sine, so a good-looking gain or phase can hide a saturated or noise-limited reading; the check must not pass on it. A hole is a place where no data was acquired (Programmer's Guide p.737); read as a voltage it is a false, plausible-looking negative value, so a record with a hole is rejected, not fitted. */
        }
        requirement def BenchToolScopeSetup {
            attribute requirementId = "FRA-CHK-11";
            subject b : BenchConfiguration;
            attribute vppPerDivisionDivisor : Real = 5 {
                @Common::OpenDecision { decider = "owner"; question = "Provisional vertical scale of amplitude Vpp / 5 per division (0.2 V/div at 1 Vpp): to be confirmed or changed."; }
            }
            attribute cyclesOnScreen : Natural = 5 {
                @Common::OpenDecision { decider = "owner"; question = "Provisional 5 stimulus cycles across the screen per frequency, time scale per division = (5 / f) / 10 s, at least 2 cycles required: to be confirmed or changed."; }
            }
            attribute recordPointCount : Natural = 1000 {
                @Common::OpenDecision { decider = "owner"; question = "Provisional record length of 1000 points: to be confirmed or changed."; }
            }
            doc /* Before the first point the bench tool shall set, on both channels, probe ratio 1:1, DC coupling, offset 0 and a vertical scale fitted to the stimulus amplitude (provisional: amplitude in Vpp divided by 5 per division, so 0.2 V per division at 1 Vpp); the WaveGen to a sine, High-Z load and offset 0; the trigger to edge mode with source CH1; the acquire type to NORMal (:ACQuire:TYPE NORMal), and the waveform transfer to BYTE format with unsigned data (:WAVeform:UNSigned ON), normal points mode, 1000 points. The bench tool never uses the acquire types AVERage or HRESolution. For each frequency f it shall set the time scale so that the screen holds at least 2 cycles (provisional: 5 cycles, time scale per division = (5 / f) / 10 s). */
            doc /* Why: the reading must not depend on whatever the scope was left set to; a fixed, stated setup makes a bench reading repeatable and keeps the record inside the ADC range. */
        }
        requirement def BenchToolOffConfirmed {
            attribute requirementId = "FRA-CHK-12";
            subject b : BenchConfiguration;
            doc /* After the WaveGen output-off command the bench tool shall wait for it to complete (an *OPC? reply or a :SYST:ERR? read) before it closes the socket, on the normal path, the error path and the interrupt path. Output off stays the last state-changing command of a run. */
            doc /* Why: closing the socket right after the command can drop it before the instrument has acted, which leaves the output on (FRA-CHK-09). */
        }

        // Command-line interface for scripted and agent control
        requirement def CliHeadless {
            attribute requirementId = "FRA-CLI-01";
            subject c : CliFrontEnd;
            doc /* The software shall offer a headless command-line interface that drives the same SweepEngine, measurement worker and InstrumentLink as the GUI, through the same worker interface (ctl), with no second sweep engine and with no GUI window needed or created. */
            doc /* Why: an agent or script must run the bench as the GUI would, with the same checks and the same safety behaviour; a second engine would drift from the first. */
        }
        requirement def CliCommandSet {
            attribute requirementId = "FRA-CLI-02";
            subject c : CliFrontEnd;
            doc /* The command-line interface shall offer the commands identify (connect and read the instrument identification), sweep, selfCheck (the RC reference check, FRA-CHK-04), exportResults and status. */
            doc /* Why: these are the steps of a scripted run (use case AgentRunsSweepFromCli). The CLI is started by the subcommand cli followed by the command name, for example fra.exe cli sweep (CliFrontEnd.commandName). */
        }
        requirement def CliSweepOptions {
            attribute requirementId = "FRA-CLI-03";
            subject c : CliFrontEnd;
            doc /* The sweep command shall take start frequency, stop frequency, points per decade, amplitude (Vpp) and every other SweepConfig setting (offset, output load, channels, probe ratios, settle time, averages, auto scale, host address, TCP port) as options or from a settings file, and shall check them with the same rules as the GUI (FRA-SWP-06, FRA-SWP-07, FRA-SWP-14). */
            doc /* Why: the CLI must not accept a sweep the GUI would refuse. Point density is the existing points-per-decade setting (FRA-SWP-04); a total-points option would be a second density rule and is not added. The settings file is a JSON file that holds the sweep settings (CliFrontEnd.settingsFileFormat). */
        }
        requirement def CliMachineOutput {
            attribute requirementId = "FRA-CLI-04";
            subject c : CliFrontEnd;
            doc /* Every command shall write exactly one JSON result object (CliResult) to stdout, may write one JSON line per measured point as progress, and shall write all human-readable log text to stderr only. */
            doc /* Why: a script parses stdout without filtering log text. How the per-point lines are switched on is open (CliFrontEnd.progressLines). */
        }
        requirement def CliExitCodes {
            attribute requirementId = "FRA-CLI-05";
            subject c : CliFrontEnd;
            doc /* The process shall end with a documented, stable exit code, with a distinct value for each of success, usage error, connection failure, typed sweep refusal (a StartRefusal such as the SWP-14 limits or the sampling rule), abort, and safe-stop failure (the output-off command could not be delivered, outputStateUnknown), and shall write the same code in CliResult.exitCode. */
            doc /* Why: a script decides what to do next from the exit code alone. The values are open (CliFrontEnd.exitCodeValues); once set they do not change between versions. */
        }
        requirement def CliNonInteractive {
            attribute requirementId = "FRA-CLI-06";
            subject c : CliFrontEnd;
            doc /* The command-line interface shall never prompt: every input comes from arguments or the settings file, and a missing or invalid input ends the command with the usage-error exit code. */
            doc /* Why: an agent with no person at the keyboard would hang on a prompt, with the WaveGen output possibly on. */
        }
        requirement def CliAbort {
            attribute requirementId = "FRA-CLI-07";
            subject c : CliFrontEnd;
            doc /* On SIGINT (Ctrl+C) or a stop request, the command-line interface shall post the same stop as the GUI Stop, which sets the same abort flag of the worker and runs the same safe WaveGen-off path (FRA-SWP-10, FRA-SAFE-01), shall wait for it no longer than the command timeout (FRA-LINK-06) and the off command's own timeout, and shall end with the abort exit code, or with the safe-stop failure exit code when the output-off command was not delivered. */
            doc /* Why: Ctrl+C is the agent's Stop; it must leave the output off exactly as the GUI Stop does, and must not hang the script. */
        }
        requirement def CliSameSafety {
            attribute requirementId = "FRA-CLI-08";
            subject s : SweepEngine;
            doc /* A sweep started from the command-line interface shall follow the same safety rules as one started from the GUI: a retry keeps the output on, the output goes off after RetryLimitReached, and the output goes off when the sweep ends or on any error (FRA-SWP-09, FRA-SAFE-01, FRA-SAFE-04, FRA-SAFE-07). */
            doc /* Why: the CLI shares the one SweepEngine, so one fail table and one off path must hold for both front ends; the CLI adds no rule of its own. */
        }
        requirement def CliInSingleExe {
            attribute requirementId = "FRA-CLI-09";
            subject k : PcSoftwarePackage;
            doc /* The command-line interface shall ship inside the same single exe as the GUI, started by the subcommand cli followed by the command name (for example fra.exe cli sweep), with no separate install. */
            doc /* Why: one deliverable (FRA-DEPLOY-02); the way it is started is the cli subcommand (CliFrontEnd.commandName). */
        }
        requirement def CliExportFormats {
            attribute requirementId = "FRA-CLI-10";
            subject c : CliFrontEnd;
            doc /* The exportResults command shall write the stored points as a CSV file (the layout of FRA-EXP-03, through the CsvExporter) or as a JSON file holding the same points with the same fields, and shall report each refusal as the same ExportOutcome as the GUI export (FRA-EXP-04). */
            doc /* Why: a script reads JSON more easily than CSV, and a person may want the CSV; both carry the same data. */
        }

        // Groups (containers; verified through their leaves).
        requirement def StimulusGroup {
            attribute requirementId = "FRA-STIM-00";
            subject b : BenchConfiguration;
            doc /* Stimulus branch: WaveGen sine, amplitude (Vpp), offset and output load. The stimulus limits are checked at the start (FRA-SWP-14). */
            requirement sineOutput : SineOutput;
            requirement stimulusAmplitude : StimulusAmplitude;
            requirement waveGenReadBack : WaveGenReadBack;
        }
        requirement def SweepGroup {
            attribute requirementId = "FRA-SWP-00";
            subject b : BenchConfiguration;
            doc /* Sweep branch: log sweep range and density, settle and averaging, range checks, point watchdog, fault response, abort, reconnect, frequency list, point order, limits. */
            requirement logSpacing : LogSpacing;
            requirement sweepRange : SweepRange;
            requirement pointsPerDecade : PointsPerDecade;
            requirement settleTime : SettleTime;
            requirement averaging : Averaging;
            requirement settingsRangeCheck : SettingsRangeCheck;
            requirement instrumentRangeCheck : InstrumentRangeCheck;
            requirement pointWatchdog : PointWatchdog;
            requirement faultResponse : FaultResponse;
            requirement abortBetweenCommands : AbortBetweenCommands;
            requirement reconnectAfterFailure : ReconnectAfterFailure;
            requirement frequencyList : FrequencyList;
            requirement pointOrder : PointOrder;
            requirement limitsRefuseWhenUnset : LimitsRefuseWhenUnset;
            requirement configWhileRunning : ConfigWhileRunning;
            requirement startUsesLastConfig : StartUsesLastConfig;
            requirement workerHostPortViaConfig : WorkerHostPortViaConfig;
            requirement eventsDrainAfterShutdown : EventsDrainAfterShutdown;
            requirement shutdownReturnsResult : ShutdownReturnsResult;
            requirement setupSettingsPersisted : SetupSettingsPersisted;
        }
        requirement def AcquisitionGroup {
            attribute requirementId = "FRA-ACQ-00";
            subject b : BenchConfiguration;
            doc /* Acquisition branch: channel select, auto vertical scale, waveform record transfer, fault reports, one acquisition for both channels, sampling rule, probe ratio scaling. */
            requirement inputChannel : InputChannel;
            requirement autoVerticalScale : AutoVerticalScale;
            requirement waveformTransfer : WaveformTransfer;
            requirement acquisitionFailedReport : AcquisitionFailedReport;
            requirement clippingReport : ClippingReport;
            requirement singleAcquisition : SingleAcquisition;
            requirement clippedFlag : ClippedFlag;
            requirement samplingRule : SamplingRule;
            requirement probeRatioScaling : ProbeRatioScaling;
            requirement probeRatioDefault : ProbeRatioDefault;
            requirement acquireModeSetup : AcquireModeSetup;
            requirement scopeProbeHold : ScopeProbeHold;
        }
        requirement def AnalysisGroup {
            attribute requirementId = "FRA-ANA-00";
            subject b : BenchConfiguration;
            doc /* Analysis branch: PC sine fit, gain in dB, phasor ratio with wrapped phase, input floor, fit quality, channel skew correction. */
            requirement sineFit : SineFit;
            requirement gainDb : GainDb;
            requirement phasorRatio : PhasorRatio;
            requirement inputAmplitudeFloor : InputAmplitudeFloor;
            requirement fitQuality : FitQuality;
            requirement channelSkewCorrection : ChannelSkewCorrection;
        }
        requirement def LinkGroup {
            attribute requirementId = "FRA-LINK-00";
            subject b : BenchConfiguration;
            doc /* Link branch: raw SCPI socket over Ethernet, connect, timeouts, error and link event reporting. */
            requirement pcRawSocket : PcRawSocket;
            requirement connectToHost : ConnectToHost;
            requirement connectTimeout : ConnectTimeout;
            requirement linkErrorReport : LinkErrorReport;
            requirement commandTimeout : CommandTimeout;
            requirement linkEventReport : LinkEventReport;
            requirement linkSingleOwner : LinkSingleOwner;
            requirement scpiReplyTextOrBlock : ScpiReplyTextOrBlock;
        }
        requirement def UiGroup {
            attribute requirementId = "FRA-UI-00";
            subject b : BenchConfiguration;
            doc /* UI branch: GUI on the PC, live Bode plot per point, Stop always available and the GUI never blocked while sweeping. */
            requirement guiOnPc : GuiOnPc;
            requirement livePlot : LivePlot;
            requirement stopAvailable : StopAlwaysAvailable;
        }
        requirement def ExportGroup {
            attribute requirementId = "FRA-EXP-00";
            subject b : BenchConfiguration;
            doc /* Export branch: CSV file of the measured points. */
            requirement csvFile : CsvFile;
            requirement csvColumns : CsvColumns;
            requirement csvLayoutFixed : CsvLayoutFixed;
            requirement csvRefusals : CsvRefusals;
            requirement exportPartial : ExportPartial;
            requirement storeClearOnStart : StoreClearOnStart;
        }
        requirement def SafetyGroup {
            attribute requirementId = "FRA-SAFE-00";
            subject b : BenchConfiguration;
            doc /* Safety branch: WaveGen output off on stop, error, disconnect and user disconnect (one requirement), connect and app exit; unknown output state reported, with the off-command timeout not re-entering; safe-stop time bound. */
            requirement outputOffOnStop : OutputOffOnStop;
            requirement outputOffOnConnect : OutputOffOnConnect;
            requirement outputOffOnAppExit : OutputOffOnAppExit;
            requirement outputUnknownReport : OutputUnknownReport;
            requirement safeStopBound : SafeStopBound;
        }
        requirement def SelfCheckGroup {
            attribute requirementId = "FRA-CHK-00";
            subject b : BenchConfiguration;
            doc /* SelfCheck branch: the RC reference DUT matches its expected curve, computed from its measured R and C; the through-connection reference run gives the channel correction. */
            requirement rcGainMatches : RcGainMatches;
            requirement rcPhaseMatches : RcPhaseMatches;
            requirement selfCheckOwner : SelfCheckOwner;
            requirement throughReference : ThroughReference;
            requirement benchToolStandalone : BenchToolStandalone;
            requirement benchToolMeasure : BenchToolMeasure;
            requirement benchToolThrough : BenchToolThrough;
            requirement benchToolSafeOff : BenchToolSafeOff;
            requirement benchToolClipGuard : BenchToolClipGuard;
            requirement benchToolScopeSetup : BenchToolScopeSetup;
            requirement benchToolOffConfirmed : BenchToolOffConfirmed;
        }
        requirement def CliGroup {
            attribute requirementId = "FRA-CLI-00";
            subject b : BenchConfiguration;
            doc /* CLI branch: headless command-line interface for scripted and AI-agent control, on the same engine as the GUI: commands, sweep options, JSON output, exit codes, no prompts, abort, same safety, one exe, export formats. */
            requirement cliHeadless : CliHeadless;
            requirement cliCommandSet : CliCommandSet;
            requirement cliSweepOptions : CliSweepOptions;
            requirement cliMachineOutput : CliMachineOutput;
            requirement cliExitCodes : CliExitCodes;
            requirement cliNonInteractive : CliNonInteractive;
            requirement cliAbort : CliAbort;
            requirement cliSameSafety : CliSameSafety;
            requirement cliInSingleExe : CliInSingleExe;
            requirement cliExportFormats : CliExportFormats;
        }
        requirement def DeployGroup {
            attribute requirementId = "FRA-DEPLOY-00";
            subject b : BenchConfiguration;
            doc /* Deploy branch: the PC software runs on Windows 11 and is delivered as a single portable exe, without a separate runtime install. */
            requirement runsOnWindows : RunsOnWindows;
            requirement windowsInstaller : WindowsInstaller;
            requirement noRuntimeInstall : NoRuntimeInstall;
        }
        requirement def FraSystemGroup {
            attribute requirementId = "FRA-SYS-00";
            subject b : BenchConfiguration;
            doc /* Top group: the bench as a frequency response analyser (PC, DSO-X 2014A with WaveGen, DUT). */
            requirement measureResponse : MeasureResponse;
            requirement presentBode : PresentBode;
            requirement operateFromPc : OperateFromPc;
            requirement safeInstrumentState : SafeInstrumentState;
            requirement stimulus : StimulusGroup;
            requirement sweep : SweepGroup;
            requirement acquisition : AcquisitionGroup;
            requirement signalAnalysis : AnalysisGroup;
            requirement link : LinkGroup;
            requirement ui : UiGroup;
            requirement dataExport : ExportGroup;
            requirement safety : SafetyGroup;
            requirement selfCheck : SelfCheckGroup;
            requirement deploy : DeployGroup;
            requirement cli : CliGroup;
        }

        requirement fraSystem : FraSystemGroup;

        satisfy fraSystem.measureResponse by System::bench;
        satisfy fraSystem.presentBode by System::bench;
        satisfy fraSystem.operateFromPc by System::bench.pc;
        satisfy fraSystem.safeInstrumentState by System::bench.pc;
        satisfy fraSystem.stimulus.sineOutput by System::bench.dso.waveGen;
        satisfy fraSystem.stimulus.stimulusAmplitude by System::bench.pc.waveGenControl;
        satisfy fraSystem.sweep.logSpacing by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.sweepRange by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.pointsPerDecade by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.settleTime by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.averaging by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.settingsRangeCheck by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.instrumentRangeCheck by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.pointWatchdog by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.faultResponse by System::bench.pc.sweepEngine;
        satisfy fraSystem.acquisition.inputChannel by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.autoVerticalScale by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.waveformTransfer by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.acquisitionFailedReport by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.clippingReport by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.singleAcquisition by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.sineFit by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.gainDb by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.link.pcRawSocket by System::bench.pc.instrumentLink;
        satisfy fraSystem.link.connectToHost by System::bench.pc.instrumentLink;
        satisfy fraSystem.link.connectTimeout by System::bench.pc.instrumentLink;
        satisfy fraSystem.link.linkErrorReport by System::bench.pc.instrumentLink;
        satisfy fraSystem.link.commandTimeout by System::bench.pc.instrumentLink;
        satisfy fraSystem.link.linkEventReport by System::bench.pc.instrumentLink;
        satisfy fraSystem.ui.guiOnPc by System::bench.pc.mainWindow;
        satisfy fraSystem.ui.livePlot by System::bench.pc.bodePlotView;
        satisfy fraSystem.ui.stopAvailable by System::bench.pc.mainWindow;
        satisfy fraSystem.dataExport.csvFile by System::bench.pc.csvExporter;
        satisfy fraSystem.dataExport.csvColumns by System::bench.pc.csvExporter;
        satisfy fraSystem.safety.outputOffOnStop by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputOffOnConnect by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputOffOnAppExit by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputUnknownReport by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.safeStopBound by System::bench.pc.sweepEngine;
        satisfy fraSystem.selfCheck.rcGainMatches by System::bench.pc.selfCheck;
        satisfy fraSystem.selfCheck.rcPhaseMatches by System::bench.pc.selfCheck;
        satisfy fraSystem.deploy.runsOnWindows by System::bench.pc;
        satisfy fraSystem.deploy.windowsInstaller by System::bench.pc.softwarePackage;
        satisfy fraSystem.deploy.noRuntimeInstall by System::bench.pc.softwarePackage;
        satisfy fraSystem.sweep.abortBetweenCommands by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.reconnectAfterFailure by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.frequencyList by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.pointOrder by System::bench.pc.sweepEngine;
        satisfy fraSystem.sweep.limitsRefuseWhenUnset by System::bench.pc.sweepEngine;
        satisfy fraSystem.acquisition.clippedFlag by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.phasorRatio by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.inputAmplitudeFloor by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.fitQuality by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.link.linkSingleOwner by System::bench.pc.instrumentLink;
        satisfy fraSystem.dataExport.csvLayoutFixed by System::bench.pc.csvExporter;
        satisfy fraSystem.dataExport.csvRefusals by System::bench.pc.csvExporter;
        satisfy fraSystem.dataExport.exportPartial by System::bench.pc.mainWindow;
        satisfy fraSystem.dataExport.storeClearOnStart by System::bench.pc.resultStore;
        satisfy fraSystem.selfCheck.selfCheckOwner by System::bench.pc.selfCheck;
        satisfy fraSystem.acquisition.samplingRule by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.probeRatioScaling by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.scopeProbeHold by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.channelSkewCorrection by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.selfCheck.throughReference by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.selfCheck.benchToolStandalone by System::bench;
        satisfy fraSystem.selfCheck.benchToolMeasure by System::bench;
        satisfy fraSystem.selfCheck.benchToolThrough by System::bench;
        satisfy fraSystem.selfCheck.benchToolSafeOff by System::bench;
        satisfy fraSystem.selfCheck.benchToolClipGuard by System::bench;
        satisfy fraSystem.selfCheck.benchToolScopeSetup by System::bench;
        satisfy fraSystem.selfCheck.benchToolOffConfirmed by System::bench;
        satisfy fraSystem.cli.cliHeadless by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliCommandSet by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliSweepOptions by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliMachineOutput by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliExitCodes by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliNonInteractive by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliAbort by System::bench.pc.cliFrontEnd;
        satisfy fraSystem.cli.cliSameSafety by System::bench.pc.sweepEngine;
        satisfy fraSystem.cli.cliInSingleExe by System::bench.pc.softwarePackage;
        satisfy fraSystem.cli.cliExportFormats by System::bench.pc.cliFrontEnd;
    }

    package Behaviour {
        private import Common::*;
        private import Bench::*;
        private import Requirements::*;

        // The operator is the actor; the bench is the subject. Each use case is traced to the requirements it realises.
        use case def ConnectToDso {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator enters the DSO host address and TCP port and connects; a failed connection is reported and the operator can connect again (FRA-SWP-11). On connect the WaveGen output is switched off (FRA-SAFE-04). Realises: FRA-LINK-03, FRA-LINK-04, FRA-SAFE-04. */
        }
        use case def ConfigureSweep {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator sets start and stop frequency, points per decade, amplitude (Vpp), offset, output load, channels, probe ratio of each channel (x1 or x10), settle time and averages. Realises: FRA-SWP-02, FRA-SWP-03, FRA-ACQ-10. */
        }
        use case def RunThroughReference {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator connects CH1 and CH2 to the same node (no DUT between them, same probe ratio on both), runs a sweep and stores the reading as the channel correction; the reading must be about 0 dB and 0 degrees within the tolerance. Realises: FRA-CHK-05, FRA-ANA-08. */
        }
        use case def RunSweep {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator starts a sweep; the bench measures gain and phase at each frequency point. Realises: FRA-SYS-01. */
        }
        use case def StopSweep {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator stops a running sweep; the WaveGen output is switched off first (FRA-SAFE-01). Realises: FRA-SAFE-01, FRA-UI-03. */
        }
        use case def WatchLiveBodePlot {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator watches the Bode plot grow point by point while the sweep runs. Realises: FRA-UI-02, FRA-SYS-02. */
        }
        use case def ExportCsv {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator saves the measured points to a CSV file. Realises: FRA-EXP-01. */
        }
        use case def AgentRunsSweepFromCli {
            subject b : BenchConfiguration;
            actor agent : ControlAgent;
            doc /* A script or AI agent runs a sweep from the command line, with no GUI and no prompt. Steps: (1) the agent runs identify with the host address and port; the JSON result shows the instrument identification, exit code success, or connectionFailure. (2) the agent runs sweep with the sweep options or a settings file; a refused sweep ends at once with the sweepRefused exit code and the StartRefusal in the JSON result. (3) while the sweep runs, one JSON line per point may appear on stdout and logs on stderr. (4) the sweep ends: the output is off, the JSON result has the point count and exit code success; Ctrl+C or a stop request instead ends it with the aborted exit code (or safeStopFailed if the off command was not delivered). (5) the agent runs exportResults for CSV or JSON, then status. Realises: FRA-CLI-01 to FRA-CLI-10. */
        }
        use case def RunRcSelfCheck {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator sweeps the RC reference DUT and compares the measured curve with the expected curve computed from the measured R and C. Realises: FRA-CHK-01, FRA-CHK-02, FRA-CHK-04 (part RcSelfCheck). */
        }

        use case connectToDso : ConnectToDso;
        use case configureSweep : ConfigureSweep;
        use case runThroughReference : RunThroughReference;
        use case runSweep : RunSweep;
        use case stopSweep : StopSweep;
        use case watchLiveBodePlot : WatchLiveBodePlot;
        use case exportCsv : ExportCsv;
        use case runRcSelfCheck : RunRcSelfCheck;
        use case agentRunsSweepFromCli : AgentRunsSweepFromCli;

        action def OperatorMainFlow {
            doc /* Operator main flow: connect (repeat on failure), optionally run the through-connection reference (RunThroughReference, FRA-CHK-05) to store the channel correction, configure, run the sweep while watching the plot, stop or let it finish, optionally export, then run again or disconnect. */
            in operator : Operator;
            in bench : BenchConfiguration;
            attribute connectOk : Boolean;
            attribute referenceWanted : Boolean;
            attribute sweepStopped : Boolean;
            attribute exportWanted : Boolean;
            attribute runAgain : Boolean;
            action connectDso;
            action throughReference;
            action configureSweep;
            action runSweep;
            action watchPlot;
            action stopSweep;
            action exportCsv;
            action disconnectDso;
            merge tryConnect;
            decide afterConnect;
            merge beforeConfigure;
            decide referenceChoice;
            merge afterReference;
            fork runAndWatch;
            join runEnded;
            decide afterRun;
            merge afterStop;
            decide afterExportChoice;
            merge afterExport;
            decide againChoice;
            first start then tryConnect;
            first tryConnect then connectDso;
            first connectDso then afterConnect;
            first afterConnect if connectOk then beforeConfigure;
            first afterConnect if not connectOk then tryConnect;
            first beforeConfigure then referenceChoice;
            first referenceChoice if referenceWanted then throughReference;
            first referenceChoice if not referenceWanted then afterReference;
            first throughReference then afterReference;
            first afterReference then configureSweep;
            first configureSweep then runAndWatch;
            first runAndWatch then runSweep;
            first runAndWatch then watchPlot;
            first runSweep then runEnded;
            first watchPlot then runEnded;
            first runEnded then afterRun;
            first afterRun if sweepStopped then stopSweep;
            first afterRun if not sweepStopped then afterStop;
            first stopSweep then afterStop;
            first afterStop then afterExportChoice;
            first afterExportChoice if exportWanted then exportCsv;
            first afterExportChoice if not exportWanted then afterExport;
            first exportCsv then afterExport;
            first afterExport then againChoice;
            first againChoice if runAgain then beforeConfigure;
            first againChoice if not runAgain then disconnectDso;
            first disconnectDso then done;
        }

        action def AgentCliFlow {
            doc /* Agent main flow from the CLI (use case AgentRunsSweepFromCli): identify, sweep, export, status. Each step is one CLI command; a non-success exit code ends the flow, and the agent reads the reason from the JSON result (FRA-CLI-05). */
            in agent : ControlAgent;
            in bench : BenchConfiguration;
            action identifyDso;
            action sweepCli;
            action exportCli;
            action statusCli;
            first start then identifyDso;
            first identifyDso then sweepCli;
            first sweepCli then exportCli;
            first exportCli then statusCli;
            first statusCli then done;
        }

        // The use cases are the scope list; their trace is the Realises text in each use case doc (a use case does not satisfy a requirement).
    }

    package Verification {
        private import Software::*;
        private import Hardware::*;
        private import Bench::*;
        private import Requirements::*;

        verification def VerifyMeasureResponse { subject b : BenchConfiguration; objective { verify fraSystem.measureResponse; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench with the RC reference DUT. Pass: the swept curve matches the expected RC curve within the FRA-CHK-01 and FRA-CHK-02 tolerances. */ }
        verification def VerifyPresentBode { subject b : BenchConfiguration; objective { verify fraSystem.presentBode; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host, synthetic points. Pass: gain (dB) and phase (degrees) are drawn against log frequency and show every stored valid point. */ }
        verification def VerifyOperateFromPc { subject p : PcHost; objective { verify fraSystem.operateFromPc; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: bench. Pass: connect, one sweep and disconnect all work from the PC over Ethernet with no USB cable attached. */ }
        verification def VerifySafeInstrumentState { subject p : PcHost; objective { verify fraSystem.safeInstrumentState; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host for stop and error paths; bench for cable pull. Pass: the WaveGen output reads off after each way a sweep can end. */ }
        verification def VerifySineOutput { subject g : WaveGen; objective { verify fraSystem.stimulus.sineOutput; } metadata VerificationMethod { kind = VerificationMethodKind::inspect; } doc /* Level: data sheet, then bench read back with the scope. Pass: the scope shows a sine at the set frequency. */ }
        verification def VerifyStimulusAmplitude { subject w : WaveGenControl; objective { verify fraSystem.stimulus.stimulusAmplitude; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, check the SCPI text for a known amplitude, offset and load; bench, read back with the scope. Pass: the scope peak-to-peak reading equals the set Vpp, the offset is as set, and the 50 ohm and high-impedance load settings differ by a factor of 2. */ }
        verification def VerifyLogSpacing { subject s : SweepEngine; objective { verify fraSystem.sweep.logSpacing; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Not a hardware result. Pass: f(i+1)/f(i) is the same for every consecutive pair. */ }
        verification def VerifySweepRange { subject s : SweepEngine; objective { verify fraSystem.sweep.sweepRange; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Pass: the first point is the start frequency and the last point is the stop frequency. */ }
        verification def VerifyPointsPerDecade { subject s : SweepEngine; objective { verify fraSystem.sweep.pointsPerDecade; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Pass: the number of points in each decade equals the setting. */ }
        verification def VerifySettleTime { subject s : SweepEngine; objective { verify fraSystem.sweep.settleTime; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. Pass: the logged wait before each acquisition is at least the settle time. */ }
        verification def VerifyAveraging { subject s : SweepEngine; objective { verify fraSystem.sweep.averaging; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, two synthetic acquisitions at +179 and -179 degrees. Pass: one acquisition request per point carries the averages, and the averaged phase is 180 degrees, not 0. */ }
        verification def VerifySettingsRangeCheck { subject s : SweepEngine; objective { verify fraSystem.sweep.settingsRangeCheck; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, one setting at a time just outside each rule. Pass: each is refused with refusedBadSettings and lastFault = startRefused. */ }
        verification def VerifyInstrumentRangeCheck { subject s : SweepEngine; objective { verify fraSystem.sweep.instrumentRangeCheck; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, start frequency just below the sine minimum, stop frequency and channel number just above the limit. Pass: each is refused with refusedInstrumentLimit; values at the limit are accepted. */ }
        verification def VerifyPointWatchdog { subject s : SweepEngine; objective { verify fraSystem.sweep.pointWatchdog; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that stops replying mid-point. Pass: PointTimedOut is raised and the output goes off. */ }
        verification def VerifyFaultResponse { subject s : SweepEngine; objective { verify fraSystem.sweep.faultResponse; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, inject each fault of the fail table (including startRefused and samplingRefused). Pass: the response and outputOffFirst of each row are observed. */ }
        verification def VerifyInputChannel { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.inputChannel; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, swap channels. Pass: the input reading follows the chosen input channel and the output reading the chosen output channel. */ }
        verification def VerifyAutoVerticalScale { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.autoVerticalScale; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench with a large stimulus. Pass: no record is clipped after the scale adjusts. */ }
        verification def VerifyWaveformTransfer { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.waveformTransfer; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. Pass: one record per used channel arrives, with its scaling fields, for every point. */ }
        verification def VerifyAcquisitionFailedReport { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.acquisitionFailedReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that returns no record. Pass: the fault acquisitionFailed is reported on acq.fault. */ }
        verification def VerifyClippingReport { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.clippingReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic clipped record; bench with a large stimulus. Pass: the fault clipped is reported. */ }
        verification def VerifySingleAcquisition { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.singleAcquisition; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that fails if two reads are made; bench, phase of a known delay. Pass: no second read is made, and the phase of the known delay equals 360 * f * delay degrees. */ }
        verification def VerifySineFit { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.sineFit; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic waveforms. Pass: amplitude and phase of each synthetic sine are recovered to the numeric precision of the test. */ }
        verification def VerifyGainDb { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.gainDb; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic waveforms, then bench. Pass: gain equals 20*log10 of the known amplitude ratio, for example 6.0206 dB for a ratio of 2. */ }
        verification def VerifyPcRawSocket { subject l : InstrumentLink; objective { verify fraSystem.link.pcRawSocket; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub, then bench. Pass: an identification query is answered over the raw TCP socket, and the stub sees plain SCPI text. */ }
        verification def VerifyConnectToHost { subject l : InstrumentLink; objective { verify fraSystem.link.connectToHost; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: bench. Pass: the connection opens at the host address and TCP port the user gave. */ }
        verification def VerifyConnectTimeout { subject l : InstrumentLink; objective { verify fraSystem.link.connectTimeout; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, unreachable address. Pass: the link event failed arrives within the connect timeout. */ }
        verification def VerifyLinkErrorReport { subject l : InstrumentLink; objective { verify fraSystem.link.linkErrorReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub that returns errors. Pass: each error reaches the caller. */ }
        verification def VerifyCommandTimeout { subject l : InstrumentLink; objective { verify fraSystem.link.commandTimeout; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub that accepts a command and never replies. Pass: the link event timedOut is raised, except for the safe-off command. */ }
        verification def VerifyLinkEventReport { subject l : InstrumentLink; objective { verify fraSystem.link.linkEventReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub; open, refuse, error and drop, one link event each. Pass: exactly one event of the matching kind for each case. */ }
        verification def VerifyGuiOnPc { subject m : MainWindow; objective { verify fraSystem.ui.guiOnPc; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host. Pass: the window offers settings, connect, start, stop, plot and export. */ }
        verification def VerifyLivePlot { subject p : BodePlotView; objective { verify fraSystem.ui.livePlot; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host, synthetic points, including points crossing the wrap point. Pass: the plot gains one point per measured point, consecutive displayed phases differ by at most 180 degrees, and the stored phase stays wrapped. */ }
        verification def VerifyStopAvailable { subject m : MainWindow; objective { verify fraSystem.ui.stopAvailable; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host with a simulated instrument that is slow; press Stop and resize the window at several points of a sweep. Pass: Stop works at every point and the window answers within the response bound. */ }
        verification def VerifyCsvFile { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvFile; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. Pass: the file holds one row per stored point. */ }
        verification def VerifyCsvColumns { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvColumns; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. Pass: the columns are in the order frequency, gainDb, phaseDeg, vinAmpl, voutAmpl, clipped, valid. */ }
        verification def VerifyOutputOffOnStop { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnStop; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument; bench for the cable pull. Pass: the output is off after each trigger: user stop, simulated link error, instrument disconnect and user disconnect during a sweep. */ }
        verification def VerifyOutputOffOnConnect { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnConnect; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument whose output starts on; bench, leave the output on, then connect. Pass: the output is off after connect, before any sweep. */ }
        verification def VerifyOutputOffOnAppExit { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnAppExit; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, close the window in each state; bench, close during a sweep. Pass: the output is off after each close. */ }
        verification def VerifyOutputUnknownReport { subject s : SweepEngine; objective { verify fraSystem.safety.outputUnknownReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, socket stub that drops before the off command is answered, and one that accepts the off command and never replies. Pass: the GUI shows "output state unknown", and the off timeout raises no CommandTimedOut and no second exit action. */ }
        verification def VerifySafeStopBound { subject s : SweepEngine; objective { verify fraSystem.safety.safeStopBound; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, time from each trigger to the off command, once the bound is set. Pass: the time is at most safeStopTime. */ }
        verification def VerifyRcGain { subject c : RcSelfCheck; objective { verify fraSystem.selfCheck.rcGainMatches; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. Compare the measured gain with RcExpectedGain computed from the measured R and C (LCR meter readings), not the nominal values. Pass: within the tolerance (OpenDecision); at fc the gain is -3.0103 dB (fc = 1591.5 Hz for the nominal 1 kOhm and 100 nF, derived). */ }
        verification def VerifyRcPhase { subject c : RcSelfCheck; objective { verify fraSystem.selfCheck.rcPhaseMatches; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. Compare the measured phase in degrees with RcExpectedPhase converted from radians. Pass: within the tolerance (OpenDecision); at fc the phase is -45 degrees. */ }
        verification def VerifyRunsOnWindows { subject p : PcHost; objective { verify fraSystem.deploy.runsOnWindows; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: a Windows PC; start the software and run a sweep. Pass: the sweep completes. */ }
        verification def VerifyWindowsInstaller { subject k : PcSoftwarePackage; objective { verify fraSystem.deploy.windowsInstaller; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: clean Windows 11 PC; copy the single exe and start it. Pass: the software starts, from one file with nothing installed. */ }
        verification def VerifyNoRuntimeInstall { subject k : PcSoftwarePackage; objective { verify fraSystem.deploy.noRuntimeInstall; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: clean Windows PC with no Python or other runtime installed. Pass: the software starts and runs a sweep. */ }
        verification def VerifyAbortBetweenCommands { subject s : SweepEngine; objective { verify fraSystem.sweep.abortBetweenCommands; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument; Stop pressed in each sub-state of sweeping. Pass: the sweep ends and the output is off in each case. */ }
        verification def VerifyReconnectAfterFailure { subject s : SweepEngine; objective { verify fraSystem.sweep.reconnectAfterFailure; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, unreachable address, then a reachable simulated instrument. Pass: the second connect succeeds without a restart. */ }
        verification def VerifyFrequencyList { subject s : SweepEngine; objective { verify fraSystem.sweep.frequencyList; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, check the list for several start, stop and density values, including stop on and off the grid. Pass: the list equals f_i of FRA-SWP-12 and ends at stop. */ }
        verification def VerifyPointOrder { subject s : SweepEngine; objective { verify fraSystem.sweep.pointOrder; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that logs its command order, with an injected AcquisitionFailed. Pass: the logged order equals FRA-SWP-13, and a retry repeats only the acquisition. */ }
        verification def VerifyLimitsRefuseWhenUnset { subject s : SweepEngine; objective { verify fraSystem.sweep.limitsRefuseWhenUnset; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, start with each limit unset in turn, then settings just above and just below each limit (amplitude range, DUT peak with the divider set and unset), once the limits are set. Pass: unset gives refusedLimitsUnset, a stimulus outside the limits gives refusedStimulusLimit, and values at the limit are accepted. */ }
        verification def VerifyConfigWhileRunning { subject s : SweepEngine; objective { verify fraSystem.sweep.configWhileRunning; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, SweepConfig posted in each state of a running sweep. Pass: an error event (a LinkEvent with kind error and a detail giving the reason), and the sweep continues with its first setup. */ }
        verification def VerifyStartUsesLastConfig { subject s : SweepEngine; objective { verify fraSystem.sweep.startUsesLastConfig; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Pass: start after a setup runs that setup; a second start with no new setup runs it again; start with no setup ever accepted gives an error event (a LinkEvent with kind error and a detail giving the reason). */ }
        verification def VerifyWorkerHostPortViaConfig { subject s : SweepEngine; objective { verify fraSystem.sweep.workerHostPortViaConfig; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, fake link recording the open request. Pass: after a SweepConfig with host and port and a connect request, the open request holds that host and port; connect with no setup gives an error event (a LinkEvent with kind error and a detail giving the reason). */ }
        verification def VerifyEventsDrainAfterShutdown { subject s : SweepEngine; objective { verify fraSystem.sweep.eventsDrainAfterShutdown; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, stop and shutdown during a sweep. Pass: after shutdown the drain still returns the events and the last SweepStatus, with outputStateUnknown as set by the safe stop. */ }
        verification def VerifyShutdownReturnsResult { subject s : SweepEngine; objective { verify fraSystem.sweep.shutdownReturnsResult; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, a worker that ends in time and one held busy past the wait. Pass: the result says ended for the first and timed out for the second. */ }
        verification def VerifySetupSettingsPersisted { subject s : SweepEngine; objective { verify fraSystem.sweep.setupSettingsPersisted; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. Pass: the settings hold each named sweep setup value and both probe ratios; a fresh settings object has every value unset except the probe ratios (x1); a setup built from the settings equals the values saved. */ }
        verification def VerifyWaveGenReadBack { subject w : WaveGenControl; objective { verify fraSystem.stimulus.waveGenReadBack; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated WaveGen that rounds the set frequency. Pass: OutputReply.actualFrequency is the rounded value, and the point and the record of that frequency hold it as actualFrequency while frequency stays the requested one. */ }
        verification def VerifyScpiReplyTextOrBlock { subject l : InstrumentLink; objective { verify fraSystem.link.scpiReplyTextOrBlock; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument answering one text query and one waveform block. Pass: the text reply has text and no data; the block reply has the bytes in data (without the block header) and no text. */ }
        verification def VerifyAcquireModeSetup { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.acquireModeSetup; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that records the commands. Pass: :ACQuire:TYPE NORMal and :WAVeform:UNSigned ON are sent before the first acquisition, and no AVERage or HRESolution command is sent. */ }
        verification def VerifyScopeProbeHold { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.scopeProbeHold; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that records the commands. Pass: after a successful link open, and again after *RST, ResetRequested and a reconnect, and before the first acquisition, :CHANnel<n>:PROBe 1 is sent for each of the two channels in use, and no other probe value is ever sent. */ }
        verification def VerifyProbeRatioDefault { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.probeRatioDefault; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, SweepConfig with no probe ratio given. Pass: both inputProbe and outputProbe are x1. */ }
        verification def VerifyClippedFlag { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.clippedFlag; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic clipped record. Pass: the point is kept with clipped = true and exported with its clipped column set. */ }
        verification def VerifyPhasorRatio { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.phasorRatio; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic phasors near +180 and -180 degrees, and at exactly -180. Pass: the phase is always in (-180, 180] and an exact -180 is reported as +180. */ }
        verification def VerifyInputAmplitudeFloor { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.inputAmplitudeFloor; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic input record of vanishing amplitude. Pass: the point has valid = false and empty gain and phase. */ }
        verification def VerifyFitQuality { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.fitQuality; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, synthetic records with added noise and with a wrong frequency. Pass: fitResidual is reported, and a point above the residual limit has valid = false. */ }
        verification def VerifyLinkSingleOwner { subject l : InstrumentLink; objective { verify fraSystem.link.linkSingleOwner; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, stub link that fails when called from a second thread. Pass: the stub never sees a call from a second thread. */ }
        verification def VerifyCsvLayoutFixed { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvLayoutFixed; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, compare the written bytes with a golden file. Pass: the bytes are identical, with the unit header row and an empty cell for an invalid point. */ }
        verification def VerifyCsvRefusals { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvRefusals; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, each refusal once. Pass: each case gives its ExportOutcome and an existing file is not overwritten. */ }
        verification def VerifyExportPartial { subject m : MainWindow; objective { verify fraSystem.dataExport.exportPartial; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host, simulated link drop in the middle of a sweep, then export. Pass: the stored points are exported. */ }
        verification def VerifyStoreClearOnStart { subject r : ResultStore; objective { verify fraSystem.dataExport.storeClearOnStart; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, two sweeps in a row; snapshot during a sweep and after a link error. Pass: the second sweep holds none of the first points, and the snapshot returns a copy in any state. */ }
        verification def VerifySelfCheckOwner { subject c : RcSelfCheck; objective { verify fraSystem.selfCheck.selfCheckOwner; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, synthetic points on and off the expected curve. Pass: pass on the curve, fail off it, notChecked while a tolerance or a measured value is unset. */ }
        verification def VerifySamplingRule { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.samplingRule; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, frequencies at, below and above the limit of N cycles and P points per cycle once N and P are set. Pass: cycles = nSamples * f / fs and pointsPerCycle = fs / f meet N and P for every accepted point, and a point that cannot meet them is refused with samplingRefused while the sweep goes on. */ }
        verification def VerifyProbeRatioScaling { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.probeRatioScaling; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic records, probe settings x1/x1, x10/x10 and x1/x10. Pass: vinAmpl and voutAmpl equal the scope value times that channel's own factor; the gain of x10/x10 equals that of x1/x1, and x1/x10 shows the 20 dB difference if one shared ratio were used. */ }
        verification def VerifyChannelSkewCorrection { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.channelSkewCorrection; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic delay of one channel and a stored correction. Pass: the corrected gain and phase equal raw minus correction, wrapped to (-180, 180], and the through-connection reading is about 0 dB and 0 degrees after the correction. */ }
        verification def VerifyThroughReference { subject a : ScopeAcquisition; objective { verify fraSystem.selfCheck.throughReference; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, CH1 and CH2 on the same node with the same probe ratio. Pass: the reading is within the tolerances (OpenDecision) of 0 dB and 0 degrees at every sweep frequency, and the reading is stored as the correction. */ }
        verification def VerifyBenchToolStandalone { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolStandalone; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, by inspection and a run with a simulated instrument. Pass: the script starts alone, takes host, optional source address, port, amplitude and frequency list, uses 5025 and 1 Vpp when they are not given, and imports no WorkerFacade or SweepEngine. */ }
        verification def VerifyBenchToolMeasure { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolMeasure; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument with synthetic CH1 and CH2 records of known gain and phase. Pass: the WaveGen is set to a sine at High-Z, each frequency gives one gain dB = 20*log10(Aout / Ain) and one phase in (-180, 180] equal to the known values. */ }
        verification def VerifyBenchToolThrough { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolThrough; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench with CH1 and CH2 on the same node, and host with synthetic points. Pass: every point within the gain and phase tolerances gives pass; one point outside either tolerance gives fail. */ }
        verification def VerifyBenchToolSafeOff { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolSafeOff; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, with an injected error and an interrupt during a run. Pass: the last command sent is the WaveGen output off in the normal, error and interrupt cases, and the error queue of the scope is reported. */ }
        verification def VerifyBenchToolClipGuard { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolClipGuard; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument with synthetic records. Pass: a record with a sample at byte 0 or 255, and a record whose fitted amplitude is under the minimum LSB count, each give an error point with a reason; a run holding such a point never reports pass; a clean record gives a normal point. */ }
        verification def VerifyBenchToolScopeSetup { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolScopeSetup; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that records the commands it receives. Pass: before the first point both channels get probe 1:1, DC coupling, offset 0 and the fitted vertical scale; the WaveGen gets sine, High-Z and offset 0; the trigger gets edge mode and source CH1; the waveform transfer gets BYTE, normal points mode and 1000 points; each frequency gets a time scale giving at least 2 cycles on screen. */ }
        verification def VerifyBenchToolOffConfirmed { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.benchToolOffConfirmed; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that delays its reply. Pass: on the normal, error and interrupt paths the socket closes only after the *OPC? reply or the :SYST:ERR? read that follows the output-off command, and output off is the last state-changing command sent. */ }
        verification def VerifyCliHeadless { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliHeadless; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, with no display available. Pass: a sweep run from the CLI reaches the same point list, fail table responses and WaveGen-off as the same sweep from the GUI, no GUI window is created, and only one SweepEngine instance exists. */ }
        verification def VerifyCliCommandSet { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliCommandSet; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Pass: each of identify, sweep, selfCheck, exportResults and status runs and writes a CliResult with its own command value. */ }
        verification def VerifyCliSweepOptions { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliSweepOptions; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Pass: the same SweepConfig given as options and as a settings file gives the same sweep, and each setting just outside a rule of FRA-SWP-06, FRA-SWP-07 or FRA-SWP-14 is refused with the same StartRefusal as the GUI. */ }
        verification def VerifyCliMachineOutput { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliMachineOutput; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, capture stdout and stderr of each command. Pass: stdout holds one parseable JSON result object (and only parseable JSON lines when progress is on), and every log line is on stderr. */ }
        verification def VerifyCliExitCodes { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliExitCodes; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument; one run per outcome (a success, a missing option, an unreachable address, a refused sweep, an abort, an off command that gets no reply). Pass: the six exit codes are distinct, each run ends with the code of its outcome, and the code equals CliResult.exitCode. */ }
        verification def VerifyCliNonInteractive { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliNonInteractive; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, stdin closed, each command run with a required input missing. Pass: no run waits for input, and each ends with the usage-error exit code. */ }
        verification def VerifyCliAbort { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliAbort; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, send SIGINT in each sub-state of sweeping and while an SCPI command is in flight. Pass: the output is off, the process ends within the command timeout plus the off command timeout with the abort exit code, and with the safe-stop failure exit code when the simulated off command gets no reply. */ }
        verification def VerifyCliSameSafety { subject s : SweepEngine; objective { verify fraSystem.cli.cliSameSafety; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument, inject AcquisitionFailed up to RetryLimitReached, a link error and a normal end, started from the CLI. Pass: a retry keeps the output on, the output is off after RetryLimitReached, after the error and at the end, as in the GUI run of the same faults. */ }
        verification def VerifyCliInSingleExe { subject k : PcSoftwarePackage; objective { verify fraSystem.cli.cliInSingleExe; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: clean Windows 11 PC with only the single exe. Pass: the exe starts the CLI by its subcommand or flag and runs identify, with nothing else installed. */ }
        verification def VerifyCliExportFormats { subject c : CliFrontEnd; objective { verify fraSystem.cli.cliExportFormats; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, stored points including an invalid one. Pass: the CSV file equals the golden file of FRA-EXP-03, the JSON file holds the same points and fields, and an existing file or an empty store gives the same ExportOutcome as the GUI export. */ }
    }
}
