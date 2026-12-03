import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';

import '../../core/transport/graphql_transport.dart';
import 'recovery_controller.dart';

class RecoveryScreen extends StatefulWidget {
  const RecoveryScreen({
    super.key,
    required this.transport,
    this.initialEmail = '',
  });

  final GraphQLTransport? transport;
  final String initialEmail;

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
      if (stage != RecoveryStage.otp) _otp.clear();
      if (stage != RecoveryStage.newPassword) {
        _password.clear();
        _confirmation.clear();
      }
      _lastStage = stage;
    }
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
    final validation = switch (stage) {
      RecoveryStage.email
          when !RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email) =>
        'Email không hợp lệ.',
      RecoveryStage.otp when _otp.text.length != 6 => 'Nhập đủ 6 chữ số.',
      RecoveryStage.newPassword when !validRecoveryPassword(password) =>
        'Dùng ít nhất 6 ký tự và tối đa 72 byte.',
      RecoveryStage.newPassword when password != _confirmation.text =>
        'Mật khẩu xác nhận chưa trùng khớp.',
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
        _controller.resetPassword(password, _confirmation.text);
      case RecoveryStage.done:
        _login();
    }
  }

  void _login() => context.go('/login', extra: _email.text.trim());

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
    final disabled = busy || stage == RecoveryStage.email && wait > 0;
    final message = _validation ?? _controller.message;
    return Scaffold(
      appBar: AppBar(
        title: Text(
          stage == RecoveryStage.newPassword
              ? 'Đặt mật khẩu mới'
              : 'Khôi phục mật khẩu',
        ),
        leading: BackButton(onPressed: _returnFromStage),
      ),
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 400),
          child: ListView(
            shrinkWrap: true,
            padding: const EdgeInsets.all(16),
            children: [
              if (stage == RecoveryStage.email)
                TextField(
                  controller: _email,
                  enabled: !busy,
                  keyboardType: TextInputType.emailAddress,
                  autofillHints: const [AutofillHints.email],
                  decoration: const InputDecoration(labelText: 'Email'),
                  onSubmitted: disabled ? null : (_) => _submit(),
                ),
              if (stage == RecoveryStage.otp) ...[
                const Text(
                  'Nếu email có tài khoản, bạn sẽ nhận được mã xác minh.',
                ),
                Text(_controller.email),
                const SizedBox(height: 12),
                TextField(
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
                TextField(
                  controller: _password,
                  enabled: !busy,
                  obscureText: true,
                  decoration: const InputDecoration(labelText: 'Mật khẩu mới'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _confirmation,
                  enabled: !busy,
                  obscureText: true,
                  decoration: const InputDecoration(
                    labelText: 'Xác nhận mật khẩu',
                  ),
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
                            wait > 0 ? 'Gửi lại sau ${wait}s' : 'Gửi mã OTP',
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
                  child: Text(wait > 0 ? 'Gửi lại sau ${wait}s' : 'Gửi lại mã'),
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
    );
  }
}
