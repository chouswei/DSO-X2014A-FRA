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
    }

    package Items {
        enum def SweepCommandCode { requestConnect; requestDisconnect; requestStart; requestStop; requestReset; requestConfigure; requestAppExit; }
        // Where the state of the sweep controller shows to the user (SweepStatus.stateName).
        enum def SweepFault { startRefused; connectFailed; linkError; instrumentDisconnected; acquisitionFailed; clipping; retryLimitReached; commandTimeout; pointTimeout; }
        enum def SweepStateName { idle; connecting; ready; sweeping; complete; failed; }
        // Why a start request was refused (FRA-SWP-06, FRA-SWP-07, FRA-SWP-14).
        enum def StartRefusal { refusedBadSettings; refusedInstrumentLimit; refusedStimulusLimit; refusedLimitsUnset; refusedNotReady; }
        enum def CommandResult { applied; refused; linkDead; timedOut; }
        enum def AcquireResult { acquired; acquisitionFailed; clipped; linkDead; timedOut; }
        enum def ExportOutcome { exported; refusedNoPoints; refusedPathInvalid; refusedWriteFailed; refusedFileExists; }
        enum def SelfCheckResult { pass; fail; notChecked; }
        // Result of one set-output command to the WaveGen (M2).
        enum def SetOutputResult { applied; refused; linkDead; timedOut; }
        // Load setting of the WaveGen output (S1): the amplitude at the DUT depends on it.
        enum def OutputLoad { fiftyOhm; highImpedance; }
        enum def LinkEventKind { connected; failed; error; lost; timedOut; }
        enum def OpenResult { opened; refusedByHost; timedOut; invalidAddress; }
        enum def AcquireFaultKind { acquisitionFailed; clipped; }
        item def ScpiCommand {
            doc /* suppressTimeoutEvent is true for the safe-off command: when it times out the link raises no timedOut link event (FRA-SAFE-09); the caller gets the result timedOut instead. */
            attribute text : String;
            attribute expectsReply : Boolean;
            attribute suppressTimeoutEvent : Boolean = false;
        }
        item def ScpiReply { attribute text : String; attribute ok : Boolean; }
        item def AnalogWave {
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute frequency : FrequencyValue;
        }
        item def InstrumentLimits {
            doc /* Instrument and DUT limits that the start check needs (FRA-SWP-07, FRA-SWP-14, FRA-STIM-06). The software has no query for them: the user (or a saved bench setup) supplies them, filled from WaveGen, DsoX2014A and TwoPortDut. An unset waveGenAmplitudeMax or dutMaxInput refuses the start (refusedLimitsUnset); an unset sine maximum or impedance does not (the frequency check is then unchecked; an unset impedance gives the conservative bound Vdut = Vopen). */
            attribute waveGenAmplitudeMax : ElectricPotentialDifferenceValue[0..1];
            attribute waveGenSineMax : FrequencyValue[0..1];
            attribute analogChannels : Natural[0..1];
            attribute dutMaxInput : ElectricPotentialDifferenceValue[0..1];
            attribute sourceImpedance : ResistanceValue[0..1];
            attribute dutInputImpedance : ResistanceValue[0..1];
        }
        item def SweepConfig {
            doc /* Range rules (S2). Values not yet set are unchecked: the rules hold only for values that are set. The rules that need an instrument limit (stop frequency against the WaveGen maximum, channel numbers against the channel count) are in FRA-SWP-07. amplitude is peak-to-peak (Vpp), at the output load given by outputLoad. */
            attribute startFrequency : FrequencyValue;
            attribute stopFrequency : FrequencyValue;
            attribute pointsPerDecade : Positive;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute outputLoad : OutputLoad;
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute settleTime : DurationValue;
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
            doc /* Complex transfer H = Vout / Vin, the ratio of the averaged phasors (FRA-ANA-04, FRA-ANA-05). gainDb = 20*log10(|H|) = 20*log10(voutAmpl/vinAmpl) in dB; phaseDeg = atan2(Im H, Re H) converted to degrees, which is phi_out - phi_in wrapped to (-180, 180]. vinAmpl and voutAmpl are the peak amplitudes of the sine fits (peak, not peak-to-peak). Both channels come from one acquisition (FRA-ACQ-07); averaging is done once, in the acquisition, on complex phasors, never on gainDb or phaseDeg. clipped is true when a record of the point was clipped (FRA-ACQ-08); the point is kept and flagged. valid is false when vinAmpl is below the input amplitude floor (FRA-ANA-06) or fitResidual is above the residual limit (FRA-ANA-07); gainDb and phaseDeg are then not meaningful and the plot and the CSV show them as empty. fitResidual is the rms of the fit residual relative to the fitted amplitude, the larger of the two channels. */
        }
        item def StimulusSetting {
            doc /* amplitude is peak-to-peak (Vpp) at the output load given by outputLoad; the peak is amplitude / 2. */
            attribute frequency : FrequencyValue;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute outputLoad : OutputLoad;
            attribute outputOn : Boolean;
        }
        item def OutputReply { attribute result : SetOutputResult; }
        item def WaveformRecord {
            doc /* One transferred record of one channel, as the sine fit takes it. Sample values are in volts after the scaling (preamble) is applied; the raw scaling fields are kept so the fit can be tested on the host with synthetic records. Field values are open (ScopeAcquisition recordLength, pointsPerPeriod). */
            attribute channel : Positive;
            attribute sampleInterval : DurationValue[0..1];
            attribute pointCount : Natural[0..1];
            attribute yIncrement : Real[0..1];
            attribute yOrigin : Real[0..1];
            attribute samples : Real[0..*];
        }
        item def CsvLayout {
            doc /* Layout of the exported CSV (FRA-EXP-03). */
            attribute headerRow : Boolean = true;
            attribute headerNames : String = "frequency_Hz,gain_dB,phase_deg,vin_V,vout_V,clipped,valid";
            attribute delimiter : String = ",";
            attribute decimalMark : String = ".";
            attribute encoding : String = "UTF-8 without byte order mark";
            attribute lineEnding : String = "CRLF";
            attribute emptyForInvalid : Boolean = true;
        }
        item def AcquireRequest {
            doc /* One request gives one averaged point: the acquisition takes the number of averages asked for, each average one acquisition of both channels (same trigger, same time base), so the phase between the channels is valid, and returns one MeasurementPoint (averaging owner: the acquisition, FRA-SWP-05). */
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute frequency : FrequencyValue;
            attribute averages : Positive;
            attribute autoScale : Boolean;
        }
        item def AcquireFault { attribute kind : AcquireFaultKind; attribute detail : String[0..1]; }
        item def OpenRequest { attribute hostAddress : String; attribute tcpPort : Natural[0..1]; attribute timeout : DurationValue[0..1]; }
        item def OpenReply { attribute result : OpenResult; }
        item def CloseRequest { attribute orderly : Boolean; }
        item def LinkEvent {
            doc /* Mapping to the sweep controller events: connected = Connected, failed = ConnectFailed, error = LinkError, lost = InstrumentDisconnected, timedOut = CommandTimedOut. The link is the only producer of CommandTimedOut (FRA-LINK-06). */
            attribute kind : LinkEventKind;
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
            doc /* Voltage at the DUT input: Vdut = Vopen * Zin / (Zsource + Zin), the divider of the WaveGen source impedance (WaveGen.sourceImpedance) and the DUT input impedance (TwoPortDut.inputImpedance). Vopen is the open-circuit (high impedance) level. The output load setting (OutputLoad) only scales the amplitude the WaveGen displays and sets, assuming that load: with the 50 ohm setting the set amplitude is the level at a 50 ohm load, so the open-circuit level is twice the set value; with the high impedance setting it is the open-circuit level. The actual DUT voltage follows this divider with the real DUT input impedance, not the setting. Because the scope measures the DUT input on its own channel and gain = Aout/Ain, the source impedance does not bias the measured gain or phase; it changes only the stimulus level actually applied, the DUT maximum input check (FRA-STIM-06, FRA-STIM-07) and the signal level on the input channel. With an impedance unset, the check uses Vdut = Vopen (zin much larger than zsource), the conservative upper bound. */
            in vopen : ElectricPotentialDifferenceValue;
            in zin : ResistanceValue;
            in zsource : ResistanceValue;
            return vdut : ElectricPotentialDifferenceValue = vopen * zin / (zsource + zin);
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
            doc /* Raw TCP socket session (host address and TCP port), SCPI I/O and error reporting over the PC Ethernet port. The LAN protocol is a raw TCP socket carrying SCPI (see the Decision on DsoX2014A.lanProtocol). The sweep engine opens and closes the session through ctl (open with address, port and timeout; close) and receives connected, failed, error and lost through events (M3). One owner serialises the commands of the single session: the measurement worker (see the Decision on SweepEngine); no other thread touches the socket (FRA-LINK-08). The link is the only producer of the link event timedOut (CommandTimedOut); the safe-off command carries suppressTimeoutEvent, so its timeout raises no event (FRA-SAFE-09). */
            port lan : EthernetPort;
            port svc : LinkService;
            port ctl : LinkControl;
            port events : LinkEventPort;
            attribute hostAddress : String[0..1];
            attribute tcpPort : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "TCP port of the raw SCPI socket: same open question as DsoX2014A.tcpPort; confirm from the Keysight programmer's guide or user guide."; }
            }
            attribute commandTimeout : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Per-command reply timeout in s for one SCPI exchange (M6): value not set. On expiry the link raises the link event timedOut (CommandTimedOut), except for the safe-off command (FRA-LINK-06, FRA-SAFE-09)."; }
            }
        }
        part def WaveGenControl {
            doc /* Sets frequency, amplitude (peak-to-peak), offset, output load and output on/off of the WaveGen, and answers each setting with an OutputReply. It checks the stimulus before it applies it (FRA-STIM-06, FRA-STIM-07). */
            port link : ~LinkService;
            port ctl : WaveGenPort;
            attribute scpiContract : String[0..1] {
                @OpenDecision { decider = "owner"; question = "WaveGen SCPI commands (:WGEN subsystem): confirm from the 2000 X-Series programmer's guide before coding."; }
            }
        }
        part def ScopeAcquisition {
            doc /* Per-channel measurement of amplitude and phase. Method: one stopped or single acquisition of both channels (same trigger and time base) is transferred to the PC; the PC fits a sine at the stimulus frequency to each record (least-squares 3-parameter sine fit at known frequency). Records of the two channels never come from different acquisitions. Gain = 20*log10(Aout/Ain) dB; phase = phi_out - phi_in, wrapped to (-180, 180] deg. With several averages, this part loops the acquisitions of one request, averages the complex phasors, then takes H = Vout/Vin, gain = 20*log10(|H|) and phase = atan2(Im H, Re H) (averaging owner, FRA-SWP-05, FRA-ANA-04, FRA-ANA-05). A failed acquisition is reported on acq.fault; a clipped record is reported on acq.fault and the point is returned with clipped = true. The sine fit itself is the host-testable action FitSine (input: WaveformRecord, no instrument access); the transfer of records is the only instrument-facing part. */
            port link : ~LinkService;
            port acq : AcquirePort;
            attribute measurementMethod : MeasurementMethod[0..1] = MeasurementMethod::waveformReadoutSineFit {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 14:25 UTC+8"; choice = "Read the waveforms to the PC and fit sines there"; reason = "Gain and phase come from one fit method on the PC, the same for both channels, and can be tested on the host with synthetic waveforms."; removedOption = "Scope built-in measurement (:MEASure VAMPlitude and phase)"; }
            }
            attribute recordLength : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "Waveform record length (points) per acquisition: not sourced."; }
            }
            attribute pointsPerPeriod : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "Samples per stimulus period used by the sine fit: not sourced."; }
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
            attribute triggerAndTimebase : String[0..1] {
                @OpenDecision { decider = "owner"; question = "Trigger source, trigger level, time base and channel-to-channel skew correction for the phase: not modelled yet."; }
            }
        }
        part def ResultStore {
            port ingest : ~PointPort;
            port feed : PointPort;
            doc /* Holds the points of the current sweep. ClearResults runs at the start of every new sweep (FRA-EXP-06); SnapshotResults returns a copy for export and the plot, in any state (FRA-EXP-07), so a partial curve can still be exported after a link error. */
            item points : MeasurementPoint[0..*];
        }
        part def BodePlotView {
            doc /* Gain (dB) and phase (degrees) against log frequency, updated per point. Phase is unwrapped for display only (FRA-UI-05); invalid points are not drawn; clipped points are drawn with a warning mark. */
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
            doc /* Start check, run on StartSweep in ready and complete: SweepConfig range rules (FRA-SWP-06), instrument limits (FRA-SWP-07), limits unset (FRA-SWP-14), stimulus against the limits (FRA-STIM-06, FRA-STIM-07). A refusal leaves the state unchanged and sets SweepStatus.startRefusal and lastFault = startRefused. */
            in config : SweepConfig;
            out result : StartRefusal[0..1];
        }
        action def ExportResultCsv {
            doc /* Write a snapshot as CSV in the CsvLayout to request.path. Refuses with an ExportOutcome; never overwrites an existing file unless request.overwriteConfirmed. */
            in request : ExportRequest;
            out result : ExportOutcome;
        }
        action def CompareToRcCurve {
            doc /* Self-check: compare the stored points with RcExpectedGain and RcExpectedPhase computed from the measured R and C (FRA-CHK-01..03); notChecked while a tolerance or a measured value is unset. */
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
            doc /* The one output-off action of the system. The sweep engine owns it; the GUI state machine only shows the effect. Rules: sent through the worker queue (single socket owner), ahead of any queued command; an in-flight command is not abandoned, the wait is bounded by commandTimeout; the off command itself carries suppressTimeoutEvent, so its timeout gives the result timedOut, sets outputStateUnknown, and raises no CommandTimedOut and no re-entry of an exit action (FRA-SAFE-09); skipped when the link was never opened (a failed connect sends nothing and leaves outputStateUnknown unchanged); skipped when the output is already known off, so each exit sends at most one command; best effort on a dead link, bounded by safeStopTime (FRA-SAFE-08). */
            out result : SetOutputResult;
        }

        part def MainWindow {
            doc /* Desktop GUI on the PC: sweep settings, connect, start, stop, plot, export. It runs on the GUI thread only: it never does instrument I/O and never blocks on the worker; it posts SweepCommand items to the worker queue through ctl and draws the SweepStatus and MeasurementPoint events it drains on its own timer (FRA-UI-04, Decision on SweepEngine). */
            attribute responseBound : DurationValue[0..1] {
                @OpenDecision { decider = "owner"; question = "Largest time the GUI thread may stay unresponsive (FRA-UI-04): value not set."; }
            }
            port ctl : ~ControlPort;
            port exportReq : ExportPort;
            ref state sweepControl : SweepEngine::SweepStates;
            state def GuiStates {
                doc /* What the user sees. It follows the sweep controller (SweepEngine::SweepStates) and does not add a second sweep machine; this machine has no actions: the output-off action (SafeOff) is the sweep engine's alone. Mapping: disconnected = controller idle or failed (a new connect works from both, a failed controller accepts ConnectRequested, so no reset is needed; requestReset is only the explicit reset); connecting = connecting; idle = ready; sweeping = sweeping; done = complete. Events: the controller events plus ExportRequested, ConfigureRequested and AppExitRequested. User events: ConnectRequested, StartSweep, StopRequested, DisconnectRequested, ExportRequested, ConfigureRequested, AppExitRequested. Error events: ConnectFailed, LinkError, InstrumentDisconnected, CommandTimedOut, PointTimedOut, RetryLimitReached. A pair with no row is ignored; in particular AcquisitionFailed and Clipped have no GUI row: the sweep continues and the GUI shows a warning (FRA-ACQ-05, FRA-ACQ-06). While the controller reports outputStateUnknown the GUI shows "output state unknown" (FRA-SAFE-07). A Paused state is not modelled (OpenDecision SweepEngine.pausedStateWanted). */
                entry; then disconnected;
                state disconnected {
                    doc /* No link to the DSO. Connect enabled; export of an earlier or partial result is possible (ExportRequested, FRA-EXP-05). */
                }
                state connecting {
                    doc /* Waiting for the connection; the connect timeout is an OpenDecision (SweepEngine.connectTimeout). */
                }
                state idle {
                    doc /* Linked and not sweeping. Settings editable; run enabled. */
                }
                state sweeping {
                    doc /* Sweep in progress; the Bode plot updates per point (FRA-UI-02); Stop is always available (FRA-UI-03). */
                }
                state done {
                    doc /* The sweep finished; the full curve is shown and can be exported. */
                }
                transition first disconnected accept ConnectRequested then connecting;
                transition first disconnected accept ExportRequested then disconnected;
                transition first disconnected accept DisconnectRequested then disconnected;
                transition first disconnected accept LinkError then disconnected;
                transition first disconnected accept InstrumentDisconnected then disconnected;
                transition first disconnected accept AppExitRequested then disconnected;
                transition first connecting accept Connected then idle;
                transition first connecting accept ConnectFailed then disconnected;
                transition first connecting accept DisconnectRequested then disconnected;
                transition first connecting accept StopRequested then disconnected;
                transition first connecting accept LinkError then disconnected;
                transition first connecting accept InstrumentDisconnected then disconnected;
                transition first connecting accept CommandTimedOut then disconnected;
                transition first connecting accept AppExitRequested then disconnected;
                transition first idle accept StartSweep then sweeping;
                transition first idle accept ExportRequested then idle;
                transition first idle accept DisconnectRequested then disconnected;
                transition first idle accept LinkError then disconnected;
                transition first idle accept InstrumentDisconnected then disconnected;
                transition first idle accept CommandTimedOut then disconnected;
                transition first idle accept AppExitRequested then disconnected;
                transition first sweeping accept SweepFinished then done;
                transition first sweeping accept StopRequested then idle;
                transition first sweeping accept DisconnectRequested then disconnected;
                transition first sweeping accept LinkError then disconnected;
                transition first sweeping accept InstrumentDisconnected then disconnected;
                transition first sweeping accept CommandTimedOut then disconnected;
                transition first sweeping accept PointTimedOut then disconnected;
                transition first sweeping accept RetryLimitReached then disconnected;
                transition first sweeping accept AppExitRequested then disconnected;
                transition first done accept StartSweep then sweeping;
                transition first done accept ConfigureRequested then idle;
                transition first done accept ExportRequested then done;
                transition first done accept DisconnectRequested then disconnected;
                transition first done accept LinkError then disconnected;
                transition first done accept InstrumentDisconnected then disconnected;
                transition first done accept CommandTimedOut then disconnected;
                transition first done accept AppExitRequested then disconnected;
            }
            exhibit state guiStates : GuiStates;
        }

        enum def DeliveryForm { windowsInstaller; singleExe; }
        part def PcSoftwarePackage {
            doc /* The deliverable of the PC software (GUI, sweep engine, instrument link) as it reaches a Windows PC. */
            attribute deliveryForm : DeliveryForm[0..*] {
                @OpenDecision { decider = "owner"; question = "Deliver as a Windows installer or as a single exe (one of; FRA-DEPLOY-02 holds for the chosen form)? The owner asked for installer or single exe."; }
            }
            attribute minWindowsVersion : String[0..1] {
                @OpenDecision { decider = "owner"; question = "Minimum supported Windows version: not stated."; }
            }
        }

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
            doc /* Sweep controller. It opens the session through link, reads link events from linkEvents, sets the WaveGen through wg and acquires through acq. It runs in the measurement worker (Decision below), together with the link, the WaveGen control and the acquisition. */
            @Decision { decider = "keeper (owner may change)"; decidedAt = "2026-12-22 15:10 UTC+8"; choice = "One measurement worker owns the instrument socket (InstrumentLink) and the SweepEngine. The GUI thread never does I/O and never blocks: it posts SweepCommand items to the worker queue and receives SweepStatus and MeasurementPoint items as events. Stop sets an abort flag that the worker checks between SCPI commands and before each point. The off command goes through the same worker (single socket owner); an in-flight command is not abandoned, and the wait is bounded by the command timeout."; reason = "Stop must work while a settle wait or an SCPI exchange is in flight, the GUI must stay responsive during a sweep, and one owner of the socket needs no lock or reply matching. The safe-stop bound then covers at most the in-flight command timeout plus the timeout of the off command itself (safeStopTime stays an OpenDecision)."; removedOption = "Sweep on the GUI thread (the GUI blocks for settle and averages); an off command that overtakes the in-flight command on a second connection"; }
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
            doc /* Fail table (M4): one row per fault. It is reference documentation for the transitions below, not a second source: the host test VerifyFaultResponse checks the transitions against it. outputOffFirst is true for each fault that ends a sweep (the off command is sent before anything else, best effort on a dead link). The two internal faults (acquisitionFailed, clipping) do not end the sweep: acquisitionFailed retries the point inside sweeping with the output on (owner: retry keeps the output on; it goes off only after retryLimitReached), up to maxRetries, then raises retryLimitReached; clipping flags the point and goes on. A failed connect (connectFailed) sends no off command: nothing was opened and nothing was switched on. */
            attribute failTable {
                attribute connectFailedRow : SweepFailureMode { attribute :>> fault = SweepFault::connectFailed; attribute :>> response = SweepResponse::goToFailedState; attribute :>> outputOffFirst = false; }
                attribute linkErrorRow : SweepFailureMode { attribute :>> fault = SweepFault::linkError; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
                attribute instrumentDisconnectedRow : SweepFailureMode { attribute :>> fault = SweepFault::instrumentDisconnected; attribute :>> response = SweepResponse::stopAndOutputOff; attribute :>> outputOffFirst = true; }
                attribute acquisitionFailedRow : SweepFailureMode { attribute :>> fault = SweepFault::acquisitionFailed; attribute :>> response = SweepResponse::retryPoint; attribute :>> outputOffFirst = false; }
                attribute clippingRow : SweepFailureMode { attribute :>> fault = SweepFault::clipping; attribute :>> response = SweepResponse::reportOnly; attribute :>> outputOffFirst = false; }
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
            doc /* Built-in WaveGen of the DSO-X 2014A. The Keysight 2000 X-Series data sheet describes a 20 MHz function generator (sine, square, ramp, pulse, DC, noise) enabled by the DSOX2WAVEGEN option; the sine frequency range and amplitude range of this unit are not confirmed here, so they stay unset. The amplitude is peak-to-peak (Vpp) and depends on the output load setting (50 ohm or high impedance). */
            @Source { kind = SourceKind::datasheet; pointer = "https://www.keysight.com/us/en/assets/7018-02733/data-sheets/5990-6618.pdf (WaveGen section, 20 MHz function generator, option DSOX2WAVEGEN)"; }
            port genOut : AnalogPort;
            attribute installed : Boolean[0..1] {
                @OpenDecision { decider = "owner"; question = "Is the WaveGen option licensed on the owner's unit? Confirm on the unit."; }
            }
            attribute sineFrequencyMax : FrequencyValue[0..1] {
                @OpenDecision { decider = "owner"; question = "WaveGen sine frequency range of the 2000 X-Series: confirm from the programmer's guide or data sheet table."; }
            }
            attribute amplitudeMax : ElectricPotentialDifferenceValue[0..1] {
                @OpenDecision { decider = "owner"; question = "WaveGen amplitude range (Vpp), load dependent: confirm from a Keysight source."; }
            }
            attribute sourceImpedance : ResistanceValue[0..1] {
                doc /* Source (output) impedance of the WaveGen. Not set: the Keysight 2000 X-Series data sheet (5990-6618) text available to this model does not state it, so it is not invented here, and no @Source is attached. It decides the voltage at the DUT input (calc VoltageAtDutInput). Until it is set, the stimulus check uses the conservative bound Vdut = Vopen (FRA-STIM-07). */
                @OpenDecision { decider = "owner"; question = "WaveGen source (output) impedance: confirm from the Keysight 2000 X-Series data sheet 5990-6618 specification table or the user guide; not stated in the text read. Needed for FRA-STIM-07."; }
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
            doc /* sampleRateMax is in samples per second. */
            attribute memoryDepth : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "Sample memory depth: confirm from a Keysight source."; }
            }
            attribute lanOnThisUnit : Boolean[0..1] {
                @OpenDecision { decider = "owner"; question = "Keysight fact sheet lists LAN as optional on the 2000 X-Series; confirm LAN on the owner's unit."; }
            }
            attribute lanProtocol : LanProtocol[0..1] = LanProtocol::rawSocket {
                @Decision { decider = "owner"; decidedAt = "2026-12-22 14:25 UTC+8"; choice = "Raw SCPI socket"; reason = "PC to DSO is a raw TCP socket carrying SCPI."; removedOption = "VXI-11"; }
            }
            attribute tcpPort : Natural[0..1] {
                @OpenDecision { decider = "owner"; question = "TCP port of the raw SCPI socket: confirm from the Keysight 2000 X-Series programmer's guide or user guide; no source cited yet."; }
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
                @OpenDecision { decider = "owner"; question = "Maximum safe input voltage (peak) of the DUT: undefined until the DUT is named. Used by FRA-STIM-06."; }
            }
            attribute inputImpedance : ResistanceValue[0..1] {
                @OpenDecision { decider = "owner"; question = "DUT input impedance: undefined."; }
            }
            attribute outputImpedance : ResistanceValue[0..1] {
                @OpenDecision { decider = "owner"; question = "DUT output impedance: undefined."; }
            }
        }

        part def RcLowPassDut :> TwoPortDut {
            doc /* Reference DUT for self-check: first-order RC low-pass. R and C are example-only nominal values, not a real part. The self-check uses the measured R and C (FRA-CHK-03), because part tolerances move fc. */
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
            doc /* Host computer running the FRA software and GUI. Ethernet (LAN, TCP/IP, raw socket carrying SCPI; host address and TCP port) is the v0.1 link; USB is out of scope for v0.1. */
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
        }
    }

    package Bench {
        private import Common::*;
        private import Hardware::*;
        part def BenchConfiguration {
            doc /* Bench configuration: PC, DSO-X 2014A with WaveGen, DUT, and the operator. Probe attenuation and loading are not modelled. */
            attribute probeLoading : String[0..1] {
                @OpenDecision { decider = "owner"; question = "Probe attenuation and loading effect on the DUT: not modelled yet."; }
            }
            part operator : Operator;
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
            doc /* Why: gain and phase need a sine excitation. Frequency and amplitude ranges of this unit are open (see WaveGen). */
        }
        requirement def StimulusAmplitude {
            attribute requirementId = "FRA-STIM-02";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall set the sine amplitude to the amplitude given by the user. */
            doc /* Why: gain and phase need a known excitation level. The amplitude is peak-to-peak (FRA-STIM-04). */
        }
        requirement def StimulusOffset {
            attribute requirementId = "FRA-STIM-03";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall set the sine offset to the offset given by the user. */
            doc /* Why: the offset keeps the DUT input in its working range. */
        }
        requirement def AmplitudeIsVpp {
            attribute requirementId = "FRA-STIM-04";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall treat the amplitude given by the user as peak-to-peak (Vpp). */
            doc /* Why: the instrument SCPI amplitude is peak-to-peak while the sine fit gives the peak; the two differ by a factor of 2. */
        }
        requirement def OutputLoadSetting {
            attribute requirementId = "FRA-STIM-05";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall set the output load (50 ohm or high impedance) given by the user. */
            doc /* Why: the amplitude at the DUT depends on the load setting by a factor of 2. The value used on the bench is open (WaveGen.outputLoadSetting). */
        }
        requirement def StimulusLimit {
            attribute requirementId = "FRA-STIM-06";
            subject w : WaveGenControl;
            attribute amplitude : ElectricPotentialDifferenceValue;
            attribute offset : ElectricPotentialDifferenceValue;
            attribute waveGenAmplitudeMax : ElectricPotentialDifferenceValue[0..1];
            attribute dutMaxInput : ElectricPotentialDifferenceValue[0..1];
            attribute sourceImpedance : ResistanceValue[0..1];
            attribute dutInputImpedance : ResistanceValue[0..1];
            attribute peakPositiveOpen : ElectricPotentialDifferenceValue;
            attribute peakNegativeOpen : ElectricPotentialDifferenceValue;
            doc /* The WaveGen control shall refuse a stimulus whose amplitude (Vpp) is above the WaveGen maximum, or whose peak level at the DUT input is above the DUT maximum input voltage. The peak level at the DUT input is the open-circuit peak level (peakPositiveOpen = offset + amplitude / 2 and peakNegativeOpen = amplitude / 2 - offset, each times 2 when the output load setting is 50 ohm, because that setting assumes a 50 ohm load) scaled by the divider Zin / (Zsource + Zin) (calc VoltageAtDutInput, FRA-STIM-07). */
            doc /* Why: a stimulus above the DUT rating can damage it. While WaveGen.amplitudeMax or TwoPortDut.maxInputVoltage is unset (OpenDecision) the start is refused, not passed (FRA-SWP-14). While an impedance is unset, the divider is taken as 1 (conservative). */
            require constraint { amplitude <= waveGenAmplitudeMax and peakPositiveOpen * dutInputImpedance / (sourceImpedance + dutInputImpedance) <= dutMaxInput and peakNegativeOpen * dutInputImpedance / (sourceImpedance + dutInputImpedance) <= dutMaxInput }
        }
        requirement def StimulusAtDut {
            attribute requirementId = "FRA-STIM-07";
            subject w : WaveGenControl;
            doc /* The WaveGen control shall check the stimulus against the DUT maximum input voltage using the voltage at the DUT input, Vdut = Vopen * Zin / (Zsource + Zin) (calc VoltageAtDutInput), and not the amplitude set on the WaveGen. */
            doc /* Why: the WaveGen source impedance and the DUT input impedance form a divider, so the set amplitude is not the level the DUT sees. The measured gain (Aout/Ain, both channels measured) and phase are not biased by it. Applies once WaveGen.sourceImpedance and TwoPortDut.inputImpedance are set (OpenDecision until then); until then Vdut = Vopen is the bound. */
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
            doc /* The sweep engine shall request, at each point, the number of averages given by the user in one acquisition request; the acquisition loops the averages and returns one averaged point. */
            doc /* Why: averaging lowers the measurement noise. One owner (the acquisition) averages, on complex phasors (FRA-ANA-04). */
        }
        requirement def SettingsRangeCheck {
            attribute requirementId = "FRA-SWP-06";
            subject s : SweepEngine;
            doc /* The sweep engine shall refuse to start a sweep whose settings break the range rules of SweepConfig (start below stop, points per decade and averages at least 1, settle time not negative, input and output channel different). */
            doc /* Why: a bad setting must not reach the instrument. A setting that is not set is unchecked. */
        }
        requirement def InstrumentRangeCheck {
            attribute requirementId = "FRA-SWP-07";
            subject s : SweepEngine;
            attribute stopFrequency : FrequencyValue;
            attribute waveGenSineMax : FrequencyValue[0..1];
            attribute inputChannel : Positive;
            attribute outputChannel : Positive;
            attribute analogChannels : Natural;
            doc /* The sweep engine shall refuse to start a sweep whose stop frequency is above the WaveGen sine maximum or whose channel number is above the number of analog channels. */
            doc /* Why: the instrument cannot do it. The limits come from the data item InstrumentLimits in SweepConfig (the user supplies them; the software has no query for them). While WaveGen.sineFrequencyMax is unset (OpenDecision), the frequency test is unchecked, not passed. */
            require constraint { stopFrequency <= waveGenSineMax and inputChannel <= analogChannels and outputChannel <= analogChannels }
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
            doc /* The acquisition shall measure the DUT input on the input channel chosen by the user. */
            doc /* Why: the DUT nodes are probed on different channels per bench. */
        }
        requirement def OutputChannel {
            attribute requirementId = "FRA-ACQ-02";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall measure the DUT output on the output channel chosen by the user. */
            doc /* Why: the DUT nodes are probed on different channels per bench. */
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
            doc /* Why: gain and phase are computed on the PC from the records (Decision on ScopeAcquisition.measurementMethod). Record length is open. */
        }
        requirement def AcquisitionFailedReport {
            attribute requirementId = "FRA-ACQ-05";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall report a failed acquisition as the fault acquisitionFailed. */
            doc /* Why: the sweep engine applies its fail table to the fault (retry up to a bound). */
        }
        requirement def ClippingReport {
            attribute requirementId = "FRA-ACQ-06";
            subject a : ScopeAcquisition;
            doc /* The acquisition shall report a clipped record as the fault clipped. */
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
        requirement def PhaseWrapped {
            attribute requirementId = "FRA-ANA-03";
            subject a : ScopeAcquisition;
            attribute phaseDeg : Real;
            doc /* The PC shall compute the phase as phi_out - phi_in, wrapped to (-180, 180] degrees, for every frequency point. */
            doc /* Why: a wrapped phase gives one unambiguous value per point. */
            require constraint { phaseDeg > -180 and phaseDeg <= 180 }
        }
        requirement def PhasorAveraging {
            attribute requirementId = "FRA-ANA-04";
            subject a : ScopeAcquisition;
            doc /* The PC shall average the complex phasors of the acquisitions of a point before it computes gain and phase, and shall not average gain in dB or phase in degrees. */
            doc /* Why: phases of +179 and -179 degrees average to 0 degrees when averaged directly, but the true mean is 180 degrees. */
        }
        // Link
        requirement def DsoRawSocket {
            attribute requirementId = "FRA-LINK-01";
            subject d : DsoX2014A;
            doc /* The DSO-X 2014A shall accept SCPI commands over a raw TCP socket on its Ethernet port. */
            doc /* Why: owner Decision on DsoX2014A.lanProtocol. LAN on the owner's unit is still open. */
        }
        requirement def PcRawSocket {
            attribute requirementId = "FRA-LINK-02";
            subject l : InstrumentLink;
            doc /* The instrument link shall exchange SCPI with the oscilloscope over a raw TCP socket on the PC Ethernet port. */
            doc /* Why: owner Decision on DsoX2014A.lanProtocol. */
        }
        requirement def ConnectToHost {
            attribute requirementId = "FRA-LINK-03";
            subject l : InstrumentLink;
            doc /* The instrument link shall connect to the oscilloscope at the host address and TCP port given by the user. */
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
            doc /* The plot view shall update the Bode plot after each measured point. */
            doc /* Why: the user watches progress and aborts early on a bad setup. */
        }
        requirement def StopAlwaysAvailable {
            attribute requirementId = "FRA-UI-03";
            subject m : MainWindow;
            doc /* The main window shall keep a Stop control available to the user for as long as a sweep is running. */
            doc /* Why: the user must be able to end a sweep at any point; Stop then switches the WaveGen output off (FRA-SAFE-01). */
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
            attribute waveGenOutputOn : Boolean;
            doc /* The sweep engine shall switch the WaveGen output off when the user stops a sweep. */
            doc /* Why: a stuck stimulus can overdrive the DUT. */
            assume constraint { stopRequested }
            require constraint { waveGenOutputOn == false }
        }
        requirement def OutputOffOnError {
            attribute requirementId = "FRA-SAFE-02";
            subject s : SweepEngine;
            attribute linkFaulted : Boolean;
            attribute waveGenOutputOn : Boolean;
            doc /* The sweep engine shall switch the WaveGen output off when a link error occurs during a sweep. */
            doc /* Why: a stuck stimulus can overdrive the DUT. On a dead link the off command is sent best effort (FRA-SAFE-07). */
            assume constraint { linkFaulted }
            require constraint { waveGenOutputOn == false }
        }
        requirement def OutputOffOnDisconnect {
            attribute requirementId = "FRA-SAFE-03";
            subject s : SweepEngine;
            attribute instrumentGone : Boolean;
            attribute waveGenOutputOn : Boolean;
            doc /* The sweep engine shall switch the WaveGen output off when the instrument disconnects during a sweep. */
            doc /* Why: a stuck stimulus can overdrive the DUT. On a dead link the off command is sent best effort (FRA-SAFE-07). */
            assume constraint { instrumentGone }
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
        requirement def OutputOffOnUserDisconnect {
            attribute requirementId = "FRA-SAFE-06";
            subject s : SweepEngine;
            doc /* The sweep engine shall switch the WaveGen output off when the user disconnects during a sweep. */
            doc /* Why: a user disconnect without a row would leave the sweep and the output running. */
        }
        requirement def OutputUnknownReport {
            attribute requirementId = "FRA-SAFE-07";
            subject s : SweepEngine;
            doc /* The sweep engine shall report "output state unknown" to the user when the off command could not be delivered. */
            doc /* Why: on a dead link the off command is sent best effort and may not arrive; the user must go and check the instrument. */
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
            doc /* The measured gain of the RC reference DUT shall match the expected gain 1/sqrt(1+(f/fc)^2), with fc from the measured R and C, within the tolerance in dB. */
            doc /* Why: self-check of the whole measurement chain. The expected gain is linear; the test is |20*log10(measured/expected)| <= tolerance, written without log10. */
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
        requirement def UseMeasuredRc {
            attribute requirementId = "FRA-CHK-03";
            subject c : RcSelfCheck;
            doc /* The self-check shall compute the expected curve from the measured R and C of the reference DUT, not from the nominal values. */
            doc /* Why: part tolerances move the corner frequency and the stop-band gain, so the nominal curve would make the check undecidable. The measured values are open (RcLowPassDut.measuredR, measuredC). */
        }
        // Deploy
        requirement def RunsOnWindows {
            attribute requirementId = "FRA-DEPLOY-01";
            subject p : PcHost;
            doc /* The PC software shall run on Windows. */
            doc /* Why: the owner's target PC runs Windows. The minimum Windows version is open (PcSoftwarePackage.minWindowsVersion). */
        }
        requirement def WindowsInstaller {
            attribute requirementId = "FRA-DEPLOY-02";
            subject k : PcSoftwarePackage;
            doc /* The PC software shall be delivered as a Windows installer or as a single self-contained exe file (one of the two, as chosen in PcSoftwarePackage.deliveryForm). */
            doc /* Why: owner ask: deployable by a Windows installer or a single exe. Which one is open (OpenDecision PcSoftwarePackage.deliveryForm); the requirement holds for the chosen form. */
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
            doc /* The sweep engine shall refuse to start a sweep, with the refusal refusedLimitsUnset, when the WaveGen amplitude maximum or the DUT maximum input voltage is unset in InstrumentLimits. */
            doc /* Why: unset must not mean unchecked for the checks that protect the DUT; the values are open decisions (WaveGen.amplitudeMax, TwoPortDut.maxInputVoltage) and the user supplies them. */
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
            doc /* The PC shall compute the transfer H = Vout / Vin as the ratio of the averaged complex phasors, the gain as 20*log10(|H|) and the phase as atan2(Im H, Re H) converted to degrees. */
            doc /* Why: atan2 of the phasor ratio gives the phase in (-180, 180] without a separate wrap step, and a phase difference near the wrap point stays correct. */
        }
        requirement def InputAmplitudeFloor {
            attribute requirementId = "FRA-ANA-06";
            subject a : ScopeAcquisition;
            doc /* The PC shall mark a point invalid (valid = false) and not compute gain and phase when the input amplitude vinAmpl is below the input amplitude floor. */
            doc /* Why: a ratio with a vanishing denominator is noise, not a measurement. The floor value is open (ScopeAcquisition.inputAmplitudeFloor). */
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
        requirement def GuiNeverBlocks {
            attribute requirementId = "FRA-UI-04";
            subject m : MainWindow;
            doc /* The main window shall not block on instrument I/O: it posts commands to the worker queue and draws status and point events, and stays responsive within the response bound while a sweep runs. */
            doc /* Why: Stop and the plot need a live GUI during settle and averages. The bound is open (MainWindow.responseBound). */
        }
        requirement def PlotPhaseUnwrap {
            attribute requirementId = "FRA-UI-05";
            subject p : BodePlotView;
            doc /* The plot view shall unwrap the phase for display only, by adding multiples of 360 degrees so that consecutive displayed points differ by at most 180 degrees; stored and exported phase stays wrapped. */
            doc /* Why: a wrapped phase draws a false vertical jump on the plot; the stored value stays one unambiguous number. */
        }
        requirement def OffTimeoutNoReentry {
            attribute requirementId = "FRA-SAFE-09";
            subject s : SweepEngine;
            doc /* When the safe-off command itself times out, the sweep engine shall set outputStateUnknown and shall not raise CommandTimedOut or re-enter an exit action. */
            doc /* Why: a timeout of the command that is part of leaving a state must not start leaving that state again. */
        }
        requirement def CsvLayoutFixed {
            attribute requirementId = "FRA-EXP-03";
            subject e : CsvExporter;
            doc /* The exporter shall write the CSV in the layout of the data item CsvLayout: header row with units, comma delimiter, point decimal mark, UTF-8 without byte order mark, CRLF line ending, empty cells for an invalid point. */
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
            doc /* The result store shall be cleared at the start of every new sweep. */
            doc /* Why: a second sweep must not mix with the first. */
        }
        requirement def StoreSnapshot {
            attribute requirementId = "FRA-EXP-07";
            subject r : ResultStore;
            doc /* The result store shall return a snapshot copy of its points for the plot and the exporter in any state. */
            doc /* Why: export and plot must not depend on a running sweep or on feed order. */
        }
        requirement def SelfCheckOwner {
            attribute requirementId = "FRA-CHK-04";
            subject c : RcSelfCheck;
            doc /* The RC self-check part shall compare the stored points of a sweep of the RC reference DUT with the expected curve from the measured R and C and report pass, fail or notChecked. */
            doc /* Why: the check needs a software owner, a result and a repeatable test; notChecked while a tolerance or a measured value is unset (all open decisions). */
        }

        // Groups (containers; verified through their leaves).
        requirement def StimulusGroup {
            attribute requirementId = "FRA-STIM-00";
            subject b : BenchConfiguration;
            doc /* Stimulus branch: WaveGen sine, amplitude (Vpp), offset, output load, stimulus limit, stimulus check at the DUT input. */
            requirement sineOutput : SineOutput;
            requirement stimulusAmplitude : StimulusAmplitude;
            requirement stimulusOffset : StimulusOffset;
            requirement amplitudeIsVpp : AmplitudeIsVpp;
            requirement outputLoadSetting : OutputLoadSetting;
            requirement stimulusLimit : StimulusLimit;
            requirement stimulusAtDut : StimulusAtDut;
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
        }
        requirement def AcquisitionGroup {
            attribute requirementId = "FRA-ACQ-00";
            subject b : BenchConfiguration;
            doc /* Acquisition branch: channel select, auto vertical scale, waveform record transfer, fault reports, one acquisition for both channels. */
            requirement inputChannel : InputChannel;
            requirement outputChannel : OutputChannel;
            requirement autoVerticalScale : AutoVerticalScale;
            requirement waveformTransfer : WaveformTransfer;
            requirement acquisitionFailedReport : AcquisitionFailedReport;
            requirement clippingReport : ClippingReport;
            requirement singleAcquisition : SingleAcquisition;
            requirement clippedFlag : ClippedFlag;
        }
        requirement def AnalysisGroup {
            attribute requirementId = "FRA-ANA-00";
            subject b : BenchConfiguration;
            doc /* Analysis branch: PC sine fit, gain in dB, wrapped phase, phasor averaging. */
            requirement sineFit : SineFit;
            requirement gainDb : GainDb;
            requirement phaseWrapped : PhaseWrapped;
            requirement phasorAveraging : PhasorAveraging;
            requirement phasorRatio : PhasorRatio;
            requirement inputAmplitudeFloor : InputAmplitudeFloor;
            requirement fitQuality : FitQuality;
        }
        requirement def LinkGroup {
            attribute requirementId = "FRA-LINK-00";
            subject b : BenchConfiguration;
            doc /* Link branch: raw SCPI socket over Ethernet, connect, timeouts, error and link event reporting. */
            requirement dsoRawSocket : DsoRawSocket;
            requirement pcRawSocket : PcRawSocket;
            requirement connectToHost : ConnectToHost;
            requirement connectTimeout : ConnectTimeout;
            requirement linkErrorReport : LinkErrorReport;
            requirement commandTimeout : CommandTimeout;
            requirement linkEventReport : LinkEventReport;
            requirement linkSingleOwner : LinkSingleOwner;
        }
        requirement def UiGroup {
            attribute requirementId = "FRA-UI-00";
            subject b : BenchConfiguration;
            doc /* UI branch: GUI on the PC, live Bode plot per point, Stop always available while sweeping. */
            requirement guiOnPc : GuiOnPc;
            requirement livePlot : LivePlot;
            requirement stopAvailable : StopAlwaysAvailable;
            requirement guiNeverBlocks : GuiNeverBlocks;
            requirement plotPhaseUnwrap : PlotPhaseUnwrap;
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
            requirement storeSnapshot : StoreSnapshot;
        }
        requirement def SafetyGroup {
            attribute requirementId = "FRA-SAFE-00";
            subject b : BenchConfiguration;
            doc /* Safety branch: WaveGen output off on stop, error, disconnect, user disconnect, connect and app exit; unknown output state reported; safe-stop time bound; off-command timeout without re-entry. */
            requirement outputOffOnStop : OutputOffOnStop;
            requirement outputOffOnError : OutputOffOnError;
            requirement outputOffOnDisconnect : OutputOffOnDisconnect;
            requirement outputOffOnConnect : OutputOffOnConnect;
            requirement outputOffOnAppExit : OutputOffOnAppExit;
            requirement outputOffOnUserDisconnect : OutputOffOnUserDisconnect;
            requirement outputUnknownReport : OutputUnknownReport;
            requirement safeStopBound : SafeStopBound;
            requirement offTimeoutNoReentry : OffTimeoutNoReentry;
        }
        requirement def SelfCheckGroup {
            attribute requirementId = "FRA-CHK-00";
            subject b : BenchConfiguration;
            doc /* SelfCheck branch: the RC reference DUT matches its expected curve, computed from its measured R and C. */
            requirement rcGainMatches : RcGainMatches;
            requirement rcPhaseMatches : RcPhaseMatches;
            requirement useMeasuredRc : UseMeasuredRc;
            requirement selfCheckOwner : SelfCheckOwner;
        }
        requirement def DeployGroup {
            attribute requirementId = "FRA-DEPLOY-00";
            subject b : BenchConfiguration;
            doc /* Deploy branch: the PC software runs on Windows and is delivered as an installer or a single exe (one of the two), without a separate runtime install. */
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
        }

        requirement fraSystem : FraSystemGroup;

        satisfy fraSystem.measureResponse by System::bench;
        satisfy fraSystem.presentBode by System::bench;
        satisfy fraSystem.operateFromPc by System::bench.pc;
        satisfy fraSystem.safeInstrumentState by System::bench.pc;
        satisfy fraSystem.stimulus.sineOutput by System::bench.dso.waveGen;
        satisfy fraSystem.stimulus.stimulusAmplitude by System::bench.pc.waveGenControl;
        satisfy fraSystem.stimulus.stimulusOffset by System::bench.pc.waveGenControl;
        satisfy fraSystem.stimulus.amplitudeIsVpp by System::bench.pc.waveGenControl;
        satisfy fraSystem.stimulus.outputLoadSetting by System::bench.pc.waveGenControl;
        satisfy fraSystem.stimulus.stimulusLimit by System::bench.pc.waveGenControl;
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
        satisfy fraSystem.acquisition.outputChannel by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.autoVerticalScale by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.waveformTransfer by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.acquisitionFailedReport by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.clippingReport by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.acquisition.singleAcquisition by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.sineFit by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.gainDb by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.phaseWrapped by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.signalAnalysis.phasorAveraging by System::bench.pc.scopeAcquisition;
        satisfy fraSystem.link.dsoRawSocket by System::bench.dso;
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
        satisfy fraSystem.safety.outputOffOnError by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputOffOnDisconnect by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputOffOnConnect by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputOffOnAppExit by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputOffOnUserDisconnect by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.outputUnknownReport by System::bench.pc.sweepEngine;
        satisfy fraSystem.safety.safeStopBound by System::bench.pc.sweepEngine;
        satisfy fraSystem.selfCheck.rcGainMatches by System::bench.pc.selfCheck;
        satisfy fraSystem.selfCheck.rcPhaseMatches by System::bench.pc.selfCheck;
        satisfy fraSystem.selfCheck.useMeasuredRc by System::bench.pc.selfCheck;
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
        satisfy fraSystem.ui.guiNeverBlocks by System::bench.pc.mainWindow;
        satisfy fraSystem.ui.plotPhaseUnwrap by System::bench.pc.bodePlotView;
        satisfy fraSystem.safety.offTimeoutNoReentry by System::bench.pc.sweepEngine;
        satisfy fraSystem.dataExport.csvLayoutFixed by System::bench.pc.csvExporter;
        satisfy fraSystem.dataExport.csvRefusals by System::bench.pc.csvExporter;
        satisfy fraSystem.dataExport.exportPartial by System::bench.pc.mainWindow;
        satisfy fraSystem.dataExport.storeClearOnStart by System::bench.pc.resultStore;
        satisfy fraSystem.dataExport.storeSnapshot by System::bench.pc.resultStore;
        satisfy fraSystem.selfCheck.selfCheckOwner by System::bench.pc.selfCheck;
        satisfy fraSystem.stimulus.stimulusAtDut by System::bench.pc.waveGenControl;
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
            doc /* The operator sets start and stop frequency, points per decade, amplitude (Vpp), offset, output load, channels, settle time and averages. Realises: FRA-SWP-02, FRA-SWP-03. */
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
        use case def RunRcSelfCheck {
            subject b : BenchConfiguration;
            actor operator : Operator;
            doc /* The operator sweeps the RC reference DUT and compares the measured curve with the expected curve computed from the measured R and C. Realises: FRA-CHK-01, FRA-CHK-02, FRA-CHK-04 (part RcSelfCheck). */
        }

        use case connectToDso : ConnectToDso;
        use case configureSweep : ConfigureSweep;
        use case runSweep : RunSweep;
        use case stopSweep : StopSweep;
        use case watchLiveBodePlot : WatchLiveBodePlot;
        use case exportCsv : ExportCsv;
        use case runRcSelfCheck : RunRcSelfCheck;

        action def OperatorMainFlow {
            doc /* Operator main flow: connect (repeat on failure), configure, run the sweep while watching the plot, stop or let it finish, optionally export, then run again or disconnect. */
            in operator : Operator;
            in bench : BenchConfiguration;
            attribute connectOk : Boolean;
            attribute sweepStopped : Boolean;
            attribute exportWanted : Boolean;
            attribute runAgain : Boolean;
            action connectDso;
            action configureSweep;
            action runSweep;
            action watchPlot;
            action stopSweep;
            action exportCsv;
            action disconnectDso;
            merge tryConnect;
            decide afterConnect;
            merge beforeConfigure;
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
            first beforeConfigure then configureSweep;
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

        // The use cases are the scope list; their trace is the Realises text in each use case doc (a use case does not satisfy a requirement).
        // The GUI state machine shows the sweep controller state; it owns no requirement of the safety branch.
        satisfy fraSystem.ui.livePlot by System::bench.pc.mainWindow.guiStates;
        satisfy fraSystem.ui.stopAvailable by System::bench.pc.mainWindow.guiStates;
    }

    package Verification {
        private import Software::*;
        private import Hardware::*;
        private import Bench::*;
        private import Requirements::*;

        verification def VerifyMeasureResponse { subject b : BenchConfiguration; objective { verify fraSystem.measureResponse; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench with the RC reference DUT. */ }
        verification def VerifyPresentBode { subject b : BenchConfiguration; objective { verify fraSystem.presentBode; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host, synthetic points. */ }
        verification def VerifyOperateFromPc { subject p : PcHost; objective { verify fraSystem.operateFromPc; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: bench. */ }
        verification def VerifySafeInstrumentState { subject p : PcHost; objective { verify fraSystem.safeInstrumentState; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host for stop and error paths; bench for cable pull. */ }
        verification def VerifySineOutput { subject g : WaveGen; objective { verify fraSystem.stimulus.sineOutput; } metadata VerificationMethod { kind = VerificationMethodKind::inspect; } doc /* Level: data sheet, then bench read back with the scope. */ }
        verification def VerifyStimulusAmplitude { subject w : WaveGenControl; objective { verify fraSystem.stimulus.stimulusAmplitude; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, read back with the scope. */ }
        verification def VerifyStimulusOffset { subject w : WaveGenControl; objective { verify fraSystem.stimulus.stimulusOffset; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, read back with the scope. */ }
        verification def VerifyAmplitudeIsVpp { subject w : WaveGenControl; objective { verify fraSystem.stimulus.amplitudeIsVpp; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, check the SCPI text for a known amplitude; bench, scope peak-to-peak reading. */ }
        verification def VerifyOutputLoadSetting { subject w : WaveGenControl; objective { verify fraSystem.stimulus.outputLoadSetting; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, same setting at both load values, scope reading differs by the expected factor. */ }
        verification def VerifyStimulusLimit { subject w : WaveGenControl; objective { verify fraSystem.stimulus.stimulusLimit; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, settings just above and just below each limit once the limits are set. */ }
        verification def VerifyLogSpacing { subject s : SweepEngine; objective { verify fraSystem.sweep.logSpacing; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. Not a hardware result. */ }
        verification def VerifySweepRange { subject s : SweepEngine; objective { verify fraSystem.sweep.sweepRange; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. */ }
        verification def VerifyPointsPerDecade { subject s : SweepEngine; objective { verify fraSystem.sweep.pointsPerDecade; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. */ }
        verification def VerifySettleTime { subject s : SweepEngine; objective { verify fraSystem.sweep.settleTime; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. */ }
        verification def VerifyAveraging { subject s : SweepEngine; objective { verify fraSystem.sweep.averaging; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. */ }
        verification def VerifySettingsRangeCheck { subject s : SweepEngine; objective { verify fraSystem.sweep.settingsRangeCheck; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, one setting at a time just outside each rule. */ }
        verification def VerifyInstrumentRangeCheck { subject s : SweepEngine; objective { verify fraSystem.sweep.instrumentRangeCheck; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, stop frequency and channel number just above the limit. */ }
        verification def VerifyPointWatchdog { subject s : SweepEngine; objective { verify fraSystem.sweep.pointWatchdog; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that stops replying mid-point. */ }
        verification def VerifyFaultResponse { subject s : SweepEngine; objective { verify fraSystem.sweep.faultResponse; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, inject each fault of the fail table; check the response and outputOffFirst. */ }
        verification def VerifyInputChannel { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.inputChannel; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, swap channels. */ }
        verification def VerifyOutputChannel { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.outputChannel; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench, swap channels. */ }
        verification def VerifyAutoVerticalScale { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.autoVerticalScale; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench with a large stimulus. */ }
        verification def VerifyWaveformTransfer { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.waveformTransfer; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. */ }
        verification def VerifyAcquisitionFailedReport { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.acquisitionFailedReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that returns no record. */ }
        verification def VerifyClippingReport { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.clippingReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic clipped record; bench with a large stimulus. */ }
        verification def VerifySingleAcquisition { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.singleAcquisition; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that fails if two reads are made; bench, phase of a known delay. */ }
        verification def VerifySineFit { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.sineFit; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic waveforms. */ }
        verification def VerifyGainDb { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.gainDb; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic waveforms, then bench. */ }
        verification def VerifyPhaseWrapped { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.phaseWrapped; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic waveforms near the wrap point. */ }
        verification def VerifyPhasorAveraging { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.phasorAveraging; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, two synthetic acquisitions at +179 and -179 degrees give 180 degrees, not 0. */ }
        verification def VerifyDsoRawSocket { subject d : DsoX2014A; objective { verify fraSystem.link.dsoRawSocket; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: bench, send an identification query over the socket. */ }
        verification def VerifyPcRawSocket { subject l : InstrumentLink; objective { verify fraSystem.link.pcRawSocket; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub, then bench. */ }
        verification def VerifyConnectToHost { subject l : InstrumentLink; objective { verify fraSystem.link.connectToHost; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: bench. */ }
        verification def VerifyConnectTimeout { subject l : InstrumentLink; objective { verify fraSystem.link.connectTimeout; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, unreachable address. */ }
        verification def VerifyLinkErrorReport { subject l : InstrumentLink; objective { verify fraSystem.link.linkErrorReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub that returns errors. */ }
        verification def VerifyCommandTimeout { subject l : InstrumentLink; objective { verify fraSystem.link.commandTimeout; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub that accepts a command and never replies. */ }
        verification def VerifyLinkEventReport { subject l : InstrumentLink; objective { verify fraSystem.link.linkEventReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a socket stub; open, refuse, error and drop, one link event each. */ }
        verification def VerifyGuiOnPc { subject m : MainWindow; objective { verify fraSystem.ui.guiOnPc; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host. */ }
        verification def VerifyLivePlot { subject p : BodePlotView; objective { verify fraSystem.ui.livePlot; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host. */ }
        verification def VerifyStopAvailable { subject m : MainWindow; objective { verify fraSystem.ui.stopAvailable; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host with a simulated instrument; press Stop at several points of a sweep. */ }
        verification def VerifyCsvFile { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvFile; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. */ }
        verification def VerifyCsvColumns { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvColumns; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host. */ }
        verification def VerifyOutputOffOnStop { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnStop; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument. */ }
        verification def VerifyOutputOffOnError { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnError; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated link error. */ }
        verification def VerifyOutputOffOnDisconnect { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnDisconnect; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host for the event; bench for cable pull. */ }
        verification def VerifyOutputOffOnConnect { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnConnect; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument whose output starts on; bench, leave the output on, then connect. */ }
        verification def VerifyOutputOffOnAppExit { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnAppExit; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, close the window in each state; bench, close during a sweep. */ }
        verification def VerifyOutputOffOnUserDisconnect { subject s : SweepEngine; objective { verify fraSystem.safety.outputOffOnUserDisconnect; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument; user disconnect during a sweep. */ }
        verification def VerifyOutputUnknownReport { subject s : SweepEngine; objective { verify fraSystem.safety.outputUnknownReport; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, socket stub that drops before the off command is answered. */ }
        verification def VerifySafeStopBound { subject s : SweepEngine; objective { verify fraSystem.safety.safeStopBound; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, time from each trigger to the off command, once the bound is set. */ }
        verification def VerifyRcGain { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.rcGainMatches; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. Compare the measured gain with RcExpectedGain computed from the measured R and C; tolerance is an OpenDecision. */ }
        verification def VerifyRcPhase { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.rcPhaseMatches; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: bench. Compare the measured phase in degrees with RcExpectedPhase converted from radians; tolerance is an OpenDecision. */ }
        verification def VerifyUseMeasuredRc { subject b : BenchConfiguration; objective { verify fraSystem.selfCheck.useMeasuredRc; } metadata VerificationMethod { kind = VerificationMethodKind::inspect; } doc /* Level: bench; inspect that the expected curve input is the LCR meter reading. */ }
        verification def VerifyRunsOnWindows { subject p : PcHost; objective { verify fraSystem.deploy.runsOnWindows; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: a Windows PC; start the software and run a sweep. */ }
        verification def VerifyWindowsInstaller { subject k : PcSoftwarePackage; objective { verify fraSystem.deploy.windowsInstaller; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: clean Windows PC; run the installer, or copy the single exe, as chosen; then start the software. */ }
        verification def VerifyNoRuntimeInstall { subject k : PcSoftwarePackage; objective { verify fraSystem.deploy.noRuntimeInstall; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: clean Windows PC with no Python or other runtime installed. */ }
        verification def VerifyAbortBetweenCommands { subject s : SweepEngine; objective { verify fraSystem.sweep.abortBetweenCommands; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument; Stop pressed in each sub-state of sweeping. */ }
        verification def VerifyReconnectAfterFailure { subject s : SweepEngine; objective { verify fraSystem.sweep.reconnectAfterFailure; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, unreachable address, then a reachable simulated instrument. */ }
        verification def VerifyFrequencyList { subject s : SweepEngine; objective { verify fraSystem.sweep.frequencyList; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, check the list for several start, stop and density values, including stop on and off the grid. */ }
        verification def VerifyPointOrder { subject s : SweepEngine; objective { verify fraSystem.sweep.pointOrder; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, simulated instrument that logs its command order, with an injected AcquisitionFailed. */ }
        verification def VerifyLimitsRefuseWhenUnset { subject s : SweepEngine; objective { verify fraSystem.sweep.limitsRefuseWhenUnset; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, start with each limit unset in turn. */ }
        verification def VerifyClippedFlag { subject a : ScopeAcquisition; objective { verify fraSystem.acquisition.clippedFlag; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic clipped record. */ }
        verification def VerifyPhasorRatio { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.phasorRatio; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with synthetic phasors near +180 and -180 degrees. */ }
        verification def VerifyInputAmplitudeFloor { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.inputAmplitudeFloor; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host with a synthetic input record of vanishing amplitude. */ }
        verification def VerifyFitQuality { subject a : ScopeAcquisition; objective { verify fraSystem.signalAnalysis.fitQuality; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, synthetic records with added noise and with a wrong frequency. */ }
        verification def VerifyLinkSingleOwner { subject l : InstrumentLink; objective { verify fraSystem.link.linkSingleOwner; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, stub link that fails when called from a second thread. */ }
        verification def VerifyGuiNeverBlocks { subject m : MainWindow; objective { verify fraSystem.ui.guiNeverBlocks; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host with a simulated instrument that is slow; press Stop and resize the window during a point. */ }
        verification def VerifyPlotPhaseUnwrap { subject p : BodePlotView; objective { verify fraSystem.ui.plotPhaseUnwrap; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, synthetic points crossing the wrap point. */ }
        verification def VerifyOffTimeoutNoReentry { subject s : SweepEngine; objective { verify fraSystem.safety.offTimeoutNoReentry; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, socket stub that accepts the off command and never replies. */ }
        verification def VerifyCsvLayoutFixed { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvLayoutFixed; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, compare the written bytes with a golden file. */ }
        verification def VerifyCsvRefusals { subject e : CsvExporter; objective { verify fraSystem.dataExport.csvRefusals; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, each refusal once. */ }
        verification def VerifyExportPartial { subject m : MainWindow; objective { verify fraSystem.dataExport.exportPartial; } metadata VerificationMethod { kind = VerificationMethodKind::demo; } doc /* Level: host, simulated link drop in the middle of a sweep, then export. */ }
        verification def VerifyStoreClearOnStart { subject r : ResultStore; objective { verify fraSystem.dataExport.storeClearOnStart; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, two sweeps in a row. */ }
        verification def VerifyStoreSnapshot { subject r : ResultStore; objective { verify fraSystem.dataExport.storeSnapshot; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, snapshot during a sweep and after a link error. */ }
        verification def VerifySelfCheckOwner { subject c : RcSelfCheck; objective { verify fraSystem.selfCheck.selfCheckOwner; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, synthetic points on and off the expected curve. */ }
        verification def VerifyStimulusAtDut { subject w : WaveGenControl; objective { verify fraSystem.stimulus.stimulusAtDut; } metadata VerificationMethod { kind = VerificationMethodKind::test; } doc /* Level: host, divider arithmetic with set impedances against the limit; bench, scope reading of the DUT input once the source impedance is known. */ }
    }
}
