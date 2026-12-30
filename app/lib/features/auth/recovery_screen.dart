import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';

import '../../core/theme/app_tokens.dart';
import '../../core/transport/graphql_transport.dart';
import 'recovery_controller.dart';

const recoveryEmailInstructions =
    'Nếu địa chỉ email hợp lệ, bạn sẽ nhận được một mã OTP qua email.';

class RecoveryScreen extends StatefulWidget {
  const RecoveryScreen({
    super.key,
    required this.transport,
    this.initialEmail = '',
    this.loginLocation = '/login',
  });

  final GraphQLTransport? transport;
  final String initialEmail;
  final String loginLocation;

  @override
  State<RecoveryScreen> createState() => _RecoveryScreenState();
}

class _RecoveryScreenState extends State<RecoveryScreen> {
  late final RecoveryController _controller;
  late final _email = TextEditingController(text: widget.initialEmail);
  final _otp = TextEditingController();
  final _password = TextEditingController();
  final _confirmation = TextEditingController();
  RecoveryStage _lastStage = RecoveryStage.email;
  String? _validation;
  bool _passwordSubmitted = false;

  @override
  void initState() {
    super.initState();
    _controller = RecoveryController(widget.transport)
      ..addListener(_onStageChange);
  }

  void _onStageChange() {
    final stage = _controller.stage;
    if (stage != _lastStage) {
      _validation = null;
      _passwordSubmitted = false;
      if (stage != RecoveryStage.otp) _otp.clear();
      if (stage != RecoveryStage.newPassword) {
        _password.clear();
        _confirmation.clear();
      }
      _lastStage = stage;
    }
    setState(() {});
  }

  String? _confirmationFormatError() {
    if (_confirmation.text.isEmpty) return 'Nhập lại mật khẩu mới.';
    if (_confirmation.text != _password.text) {
      return 'Mật khẩu xác nhận chưa trùng khớp.';
    }
    return null;
  }

  void _onPasswordEdited({required bool passwordChanged}) {
    _controller.clearPasswordErrors(passwordChanged: passwordChanged);
    setState(() {});
  }

  @override
  void dispose() {
    _controller.dispose();
    _email.dispose();
    _otp.dispose();
    _password.dispose();
    _confirmation.dispose();
    super.dispose();
  }

  void _submit() {
    final stage = _controller.stage;
    final password = _password.text;
    final email = _email.text.trim();
    if (stage == RecoveryStage.newPassword) {
      setState(() => _passwordSubmitted = true);
      if (newPasswordFormatError(password) == null &&
          _confirmationFormatError() == null) {
        _controller.resetPassword(password, _confirmation.text);
      }
      return;
    }
    final validation = switch (stage) {
      RecoveryStage.email
          when !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email) =>
        'Email không hợp lệ.',
      RecoveryStage.otp when _otp.text.length != 6 => 'Nhập đủ 6 chữ số.',
      _ => null,
    };
    setState(() => _validation = validation);
    if (validation != null) return;
    switch (stage) {
      case RecoveryStage.email:
        _controller.requestOtp(email);
      case RecoveryStage.otp:
        _controller.verifyOtp(_otp.text);
      case RecoveryStage.newPassword:
        break;
      case RecoveryStage.done:
        _login();
    }
  }

  void _login() => context.go(widget.loginLocation, extra: _email.text.trim());

  void _returnFromStage() {
    if (_controller.stage == RecoveryStage.otp ||
        _controller.stage == RecoveryStage.newPassword) {
      _controller.changeEmail();
    } else {
      _login();
    }
  }

  @override
  Widget build(BuildContext context) {
    final stage = _controller.stage;
    final busy = _controller.busy;
    final wait = _controller.retrySeconds;
    final enteringEmail = stage == RecoveryStage.email;
    final enteringOtp = stage == RecoveryStage.otp;
    final disabled = busy || enteringEmail && wait > 0;
    final hasPassword = _password.text.isNotEmpty;
    final hasConfirmation = _confirmation.text.isNotEmpty;
    final passwordError =
        _controller.passwordError ??
        (hasPassword || _passwordSubmitted
            ? newPasswordFormatError(_password.text)
            : null);
    final confirmationError =
        _controller.confirmationError ??
        (hasConfirmation || _passwordSubmitted
            ? _confirmationFormatError()
            : null);
    final message = _validation ?? _controller.message;
    return Scaffold(
      backgroundColor: AppTokens.canvas,
      appBar: AppBar(
        title: const Text('Khôi phục mật khẩu'),
        leading: BackButton(onPressed: _returnFromStage),
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 440),
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(AppTokens.space16),
            child: Container(
              padding: const EdgeInsets.all(AppTokens.space24),
              decoration: BoxDecoration(
                color: AppTokens.surface,
                borderRadius: BorderRadius.circular(AppTokens.panelRadius),
                border: Border.all(color: AppTokens.border),
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (enteringEmail || enteringOtp) ...[
                    Text(
                      enteringOtp
                          ? '$recoveryEmailInstructions Vui lòng nhập mã bên dưới.'
                          : recoveryEmailInstructions,
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      autocorrect: false,
                      enableSuggestions: false,
                      key: const ValueKey('recovery_email'),
                      controller: _email,
                      readOnly: enteringOtp || busy,
                      keyboardType: TextInputType.emailAddress,
                      autofillHints: const [AutofillHints.email],
                      decoration: const InputDecoration(labelText: 'Email'),
                      onSubmitted: enteringEmail && !disabled
                          ? (_) => _submit()
                          : null,
                    ),
                  ],
                  if (enteringOtp) ...[
                    const SizedBox(height: 12),
                    TextField(
                      autocorrect: false,
                      enableSuggestions: false,
                      key: const ValueKey('recovery_otp'),
                      controller: _otp,
                      enabled: !busy,
                      keyboardType: TextInputType.number,
                      inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                      autofillHints: const [AutofillHints.oneTimeCode],
                      maxLength: 6,
                      decoration: const InputDecoration(labelText: 'Mã OTP'),
                      onSubmitted: busy ? null : (_) => _submit(),
                    ),
                  ],
                  if (stage == RecoveryStage.newPassword) ...[
                    Text(
                      'Đặt mật khẩu mới',
                      style: Theme.of(context).textTheme.titleLarge,
                    ),
                    const SizedBox(height: 8),
                    const Text(
                      '$newPasswordHint '
                      'Mật khẩu mới phải khác mật khẩu gần nhất.',
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      autocorrect: false,
                      enableSuggestions: false,
                      controller: _password,
                      enabled: !busy,
                      obscureText: true,
                      decoration: InputDecoration(
                        labelText: 'Mật khẩu mới',
                        errorText: passwordError,
                        errorMaxLines: 2,
                        helperText: hasPassword && passwordError == null
                            ? 'Đúng định dạng. App sẽ kiểm tra trùng khi bạn lưu.'
                            : null,
                        helperMaxLines: 2,
                      ),
                      onChanged: (_) =>
                          _onPasswordEdited(passwordChanged: true),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      autocorrect: false,
                      enableSuggestions: false,
                      controller: _confirmation,
                      enabled: !busy,
                      obscureText: true,
                      decoration: InputDecoration(
                        labelText: 'Xác nhận mật khẩu',
                        errorText: confirmationError,
                        helperText: hasConfirmation && confirmationError == null
                            ? 'Hai mật khẩu khớp nhau.'
                            : null,
                      ),
                      onChanged: (_) =>
                          _onPasswordEdited(passwordChanged: false),
                      onSubmitted: busy ? null : (_) => _submit(),
                    ),
                  ],
                  if (stage == RecoveryStage.done)
                    const Text('Mật khẩu đã được đặt lại.'),
                  if (message != null)
                    Semantics(
                      liveRegion: true,
                      child: Text(
                        message,
                        style: TextStyle(
                          color: Theme.of(context).colorScheme.error,
                        ),
                      ),
                    ),
                  const SizedBox(height: 16),
                  FilledButton(
                    onPressed: disabled ? null : _submit,
                    child: Text(
                      busy
                          ? 'Đang gửi…'
                          : switch (stage) {
                              RecoveryStage.email =>
                                wait > 0
                                    ? 'Gửi lại sau ${wait}s'
                                    : 'Gửi mã OTP',
                              RecoveryStage.otp => 'Xác minh mã',
                              RecoveryStage.newPassword => 'Đặt lại mật khẩu',
                              RecoveryStage.done => 'Về đăng nhập',
                            },
                    ),
                  ),
                  if (stage == RecoveryStage.otp) ...[
                    TextButton(
                      onPressed: busy || wait > 0
                          ? null
                          : () {
                              _otp.clear();
                              setState(() => _validation = null);
                              _controller.requestOtp(_email.text);
                            },
                      child: Text(
                        wait > 0 ? 'Gửi lại sau ${wait}s' : 'Gửi lại mã',
                      ),
                    ),
                    TextButton(
                      onPressed: _controller.changeEmail,
                      child: const Text('Đổi email'),
                    ),
                  ],
                  if (stage == RecoveryStage.newPassword)
                    TextButton(
                      onPressed: _login,
                      child: const Text('Về đăng nhập'),
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
