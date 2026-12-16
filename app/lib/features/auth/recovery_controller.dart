import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';

import '../../core/failure/app_failure.dart';
import '../../core/transport/graphql_transport.dart';
import '../../core/transport/transport_response.dart';

enum RecoveryStage { email, otp, newPassword, done }

const newPasswordMinLength = 6;
const newPasswordHint =
    'Dùng ít nhất $newPasswordMinLength ký tự, có chữ hoa và chữ thường.';

const passwordCaseRequired =
    'Mật khẩu phải có ít nhất một chữ hoa và một chữ thường.';
final _uppercaseLetter = RegExp(r'\p{Lu}', unicode: true);
final _lowercaseLetter = RegExp(r'\p{Ll}', unicode: true);

final class RecoveryController extends ChangeNotifier {
  RecoveryController(this._transport);

  final GraphQLTransport? _transport;
  RecoveryStage stage = RecoveryStage.email;
  String email = '';
  String? message;
  String? passwordError;
  String? confirmationError;
  bool busy = false;
  String? _token;
  DateTime? _expiresAt;
  DateTime? _retryAt;
  Timer? _ticker;
  int _generation = 0;

  int get retrySeconds {
    final milliseconds = _retryAt?.difference(DateTime.now()).inMilliseconds;
    return milliseconds == null || milliseconds <= 0
        ? 0
        : (milliseconds + 999) ~/ 1000;
  }

  void changeEmail([String? notice]) {
    _generation++;
    _token = null;
    _expiresAt = null;
    _retryAt = null;
    _ticker?.cancel();
    stage = RecoveryStage.email;
    message = notice;
    passwordError = null;
    confirmationError = null;
    busy = false;
    notifyListeners();
  }

  void requestOtp(String rawEmail) {
    if (stage != RecoveryStage.email && stage != RecoveryStage.otp) return;
    if (busy || retrySeconds > 0) return;
    final resend = stage == RecoveryStage.otp;
    final address = resend ? email : rawEmail.trim();
    final operation = resend ? 'resendResetOtp' : 'requestPasswordReset';
    unawaited(
      _send(
        operation,
        resend
            ? r'mutation ResendResetOtp($input: ResendResetOtpInput!) { resendResetOtp(input: $input) { accepted retryAfterSeconds } }'
            : r'mutation RequestPasswordReset($input: RequestPasswordResetInput!) { requestPasswordReset(input: $input) { accepted retryAfterSeconds } }',
        {'email': address},
        (data) {
          if (data['accepted'] != true) return false;
          email = address;
          stage = RecoveryStage.otp;
          _waitFor(data['retryAfterSeconds']);
          return true;
        },
      ),
    );
  }

  void verifyOtp(String code) {
    if (busy || stage != RecoveryStage.otp) return;
    unawaited(
      _send(
        'verifyPasswordResetOtp',
        r'mutation VerifyPasswordResetOtp($input: VerifyPasswordResetOtpInput!) { verifyPasswordResetOtp(input: $input) { resetToken expiresInSeconds } }',
        {'email': email, 'otp': code},
        (data) {
          final token = data['resetToken'];
          final ttl = data['expiresInSeconds'];
          if (token is! String || token.isEmpty || ttl is! int || ttl <= 0) {
            return false;
          }
          _token = token;
          _expiresAt = DateTime.now().add(Duration(seconds: ttl));
          _retryAt = null;
          _ticker?.cancel();
          stage = RecoveryStage.newPassword;
          return true;
        },
      ),
    );
  }

  void resetPassword(String password, String confirmation) {
    if (busy || stage != RecoveryStage.newPassword) return;
    final expiresAt = _expiresAt;
    if (_token == null ||
        expiresAt == null ||
        !expiresAt.isAfter(DateTime.now())) {
      changeEmail('Quyền đặt lại mật khẩu đã hết hiệu lực.');
      return;
    }
    unawaited(
      _send(
        'resetPassword',
        r'mutation ResetPassword($input: ResetPasswordInput!) { resetPassword(input: $input) { success } }',
        {
          'resetToken': _token,
          'newPassword': password,
          'confirmPassword': confirmation,
        },
        (data) {
          if (data['success'] != true) return false;
          _token = null;
          _expiresAt = null;
          stage = RecoveryStage.done;
          return true;
        },
      ),
    );
  }

  void clearPasswordErrors({required bool passwordChanged}) {
    if ((!passwordChanged || passwordError == null) &&
        confirmationError == null) {
      return;
    }
    if (passwordChanged) passwordError = null;
    confirmationError = null;
    notifyListeners();
  }

  Future<void> _send(
    String operation,
    String document,
    JsonMap fields,
    bool Function(JsonMap) apply,
  ) async {
    final generation = _generation;
    busy = true;
    message = null;
    passwordError = null;
    confirmationError = null;
    notifyListeners();
    final response =
        await _transport?.mutate(
          document,
          auth: AuthMode.none,
          variables: {'input': fields},
        ) ??
        const TransportResponse(issue: TransportIssue.network);
    if (generation != _generation) return;
    busy = false;
    if (response.isSuccess) {
      final payload = response.data?[operation];
      if (payload is! JsonMap || !apply(payload)) {
        message = 'Chưa xác nhận được kết quả. Vui lòng thử lại.';
      }
    } else {
      final failure = AppFailure.fromTransport(response, mutation: true);
      if (failure.kind == FailureKind.unauthenticated &&
          stage == RecoveryStage.newPassword) {
        changeEmail('Quyền đặt lại mật khẩu đã hết hiệu lực.');
        return;
      }
      _waitFor(failure.retryAfterSeconds);
      final passwordCode =
          failure.fieldErrors['newPassword'] ?? failure.fieldErrors['password'];
      passwordError = switch (passwordCode) {
        'PASSWORD_REUSED' => 'Mật khẩu mới phải khác mật khẩu gần nhất.',
        'PASSWORD_CASE_REQUIRED' => passwordCaseRequired,
        'PASSWORD_INVALID' =>
          'Mật khẩu cần ít nhất $newPasswordMinLength ký tự và tối đa 72 byte.',
        'PASSWORD_BLOCKED' =>
          'Mật khẩu quá phổ biến hoặc từng bị lộ. Hãy chọn mật khẩu khác.',
        _ => null,
      };
      if (failure.fieldErrors['confirmPassword'] == 'PASSWORD_MISMATCH') {
        confirmationError = 'Mật khẩu xác nhận chưa trùng khớp.';
      }
      if (passwordError != null || confirmationError != null) {
        notifyListeners();
        return;
      }
      message = switch (failure.kind) {
        FailureKind.serviceUnavailable => serviceUnavailableMessage,
        FailureKind.rateLimited =>
          'Bạn đã gửi quá nhiều yêu cầu. Vui lòng thử lại sau.',
        FailureKind.validation
            when failure.fieldErrors['otp'] == 'OTP_INVALID' =>
          'Mã không hợp lệ hoặc đã hết hạn.',
        FailureKind.validation
            when failure.fieldErrors['email'] == 'EMAIL_INVALID' =>
          'Email không hợp lệ.',
        FailureKind.validation => 'Vui lòng kiểm tra lại thông tin đã nhập.',
        _ when stage == RecoveryStage.newPassword => 'Chưa xác nhận được kết quả. Bạn có thể thử đăng nhập với mật khẩu mới.',
        _ => 'Chưa xác nhận được kết quả. Vui lòng thử lại.',
      };
    }
    notifyListeners();
  }

  void _waitFor(Object? seconds) {
    if (seconds is! int || seconds <= 0) return;
    _retryAt = DateTime.now().add(Duration(seconds: seconds));
    _ticker?.cancel();
    _ticker = Timer.periodic(const Duration(seconds: 1), (timer) {
      if (retrySeconds == 0) timer.cancel();
      notifyListeners();
    });
  }

  @override
  void dispose() {
    _generation++;
    _token = null;
    _expiresAt = null;
    _ticker?.cancel();
    super.dispose();
  }
}

String? newPasswordFormatError(String value) {
  if (value.runes.length < newPasswordMinLength) {
    return 'Mật khẩu cần ít nhất $newPasswordMinLength ký tự.';
  }
  if (utf8.encode(value).length > 72) return 'Mật khẩu vượt quá 72 byte.';
  if (!_uppercaseLetter.hasMatch(value) || !_lowercaseLetter.hasMatch(value)) {
    return passwordCaseRequired;
  }
  return null;
}
