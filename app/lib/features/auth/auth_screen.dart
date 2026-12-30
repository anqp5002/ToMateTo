import 'dart:async';

import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import '../../core/failure/app_failure.dart';
import '../../core/navigation/navigation_context.dart';
import '../../core/theme/app_tokens.dart';
import '../../shared/widgets/editorial_motion.dart';
import 'recovery_controller.dart'
    show
        newPasswordFormatError,
        newPasswordHint,
        newPasswordMinLength,
        passwordCaseRequired;
import 'session_controller.dart';

class AuthScreen extends StatefulWidget {
  const AuthScreen({
    super.key,
    required this.session,
    required this.navigation,
    required this.register,
    this.initialEmail = '',
    this.expired = false,
    this.forPostAction = false,
    this.returnTarget,
  });

  final SessionController session;
  final NavigationContext navigation;
  final bool register;
  final String initialEmail;
  final bool expired;
  final bool forPostAction;
  final InternalTarget? returnTarget;

  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

enum _UsernameCheck { checking, available, taken, unavailable }

const _usernameTakenMessage =
    'Tên đăng nhập đã được sử dụng. Vui lòng chọn tên khác.';

class _AuthScreenState extends State<AuthScreen> {
  String _authPath(String path) => widget.returnTarget?.authPath(path) ?? path;
  String get _backPath {
    final target = widget.returnTarget;
    if (target == null) return widget.navigation.back().path;
    return target.requiresSession ? '/' : target.path;
  }

  final _form = GlobalKey<FormState>();
  late final _email = TextEditingController(text: widget.initialEmail);
  final _username = TextEditingController();
  final _name = TextEditingController();
  final _password = TextEditingController();
  final _confirmation = TextEditingController();
  final _otp = TextEditingController();
  final _emailFocus = FocusNode();
  final _usernameFocus = FocusNode();
  final _nameFocus = FocusNode();
  final _passwordFocus = FocusNode();
  final _confirmationFocus = FocusNode();
  AppFailure? _failure;
  bool _awaitingRegistrationCode = false;
  bool _showPassword = false;
  bool _showConfirmation = false;
  Timer? _usernameTimer;
  int _usernameCheckVersion = 0;
  _UsernameCheck? _usernameCheck;

  @override
  void dispose() {
    _usernameTimer?.cancel();
    _email.dispose();
    _username.dispose();
    _name.dispose();
    _password.dispose();
    _confirmation.dispose();
    _otp.dispose();
    _emailFocus.dispose();
    _usernameFocus.dispose();
    _nameFocus.dispose();
    _passwordFocus.dispose();
    _confirmationFocus.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (!_awaitingRegistrationCode && _usernameCheck == _UsernameCheck.taken) {
      _usernameFocus.requestFocus();
      return;
    }
    setState(() => _failure = null);
    if (!_form.currentState!.validate()) {
      if (_awaitingRegistrationCode) return;
      if (widget.register && !_validUsername(_username.text)) {
        _usernameFocus.requestFocus();
      } else if (widget.register && _name.text.trim().isEmpty) {
        _nameFocus.requestFocus();
      } else if (_email.text.trim().isEmpty ||
          widget.register && !_validEmail(_email.text)) {
        _emailFocus.requestFocus();
      } else if (widget.register &&
          newPasswordFormatError(_password.text) == null &&
          _confirmation.text != _password.text) {
        _confirmationFocus.requestFocus();
      } else {
        _passwordFocus.requestFocus();
      }
      return;
    }
    _usernameTimer?.cancel();
    _usernameCheckVersion++;
    _usernameCheck = null;
    final success = _awaitingRegistrationCode
        ? await widget.session.verifyRegistration(_email.text.trim(), _otp.text)
        : await widget.session.authenticate(
            _email.text.trim(),
            _password.text,
            widget.register ? _name.text.trim() : null,
            username: widget.register ? _username.text.trim() : null,
            confirmation: widget.register ? _confirmation.text : null,
          );
    if (!mounted) return;
    if (success) {
      if (widget.register && !_awaitingRegistrationCode) {
        _password.clear();
        _confirmation.clear();
        setState(() {
          _awaitingRegistrationCode = true;
          _showPassword = false;
          _showConfirmation = false;
        });
        return;
      }
      final destination = widget.navigation.resume(true);
      context.go((widget.returnTarget ?? destination).path);
      return;
    }
    final failure = widget.session.failure;
    final errors = failure?.fieldErrors;
    final usernameTaken = errors?['username'] == 'USERNAME_EXISTS';
    if (usernameTaken) _otp.clear();
    setState(() {
      _failure = failure;
      if (usernameTaken) _awaitingRegistrationCode = false;
    });
    if (errors?.containsKey('username') ?? false) {
      _usernameFocus.requestFocus();
    } else if (errors?.containsKey('displayName') ?? false) {
      _nameFocus.requestFocus();
    } else if (errors?.containsKey('email') ?? false) {
      _emailFocus.requestFocus();
    } else if (errors?.containsKey('password') ?? false) {
      _passwordFocus.requestFocus();
    } else if (errors?.containsKey('confirmPassword') ?? false) {
      _confirmationFocus.requestFocus();
    }
  }

  bool _validEmail(String value) =>
      RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(value.trim());
  bool _validUsername(String value) =>
      RegExp(r'^[A-Za-z0-9_]{3,30}$').hasMatch(value.trim());

  void _passwordEdited({required bool confirmationOnly}) {
    setState(() {
      final errors = _failure?.fieldErrors;
      if ((errors?.containsKey('confirmPassword') ?? false) ||
          (!confirmationOnly && (errors?.containsKey('password') ?? false))) {
        _failure = null;
      }
    });
  }

  void _checkUsername(String raw) {
    _usernameTimer?.cancel();
    final version = ++_usernameCheckVersion;
    final username = raw.trim();
    final valid = _validUsername(username);
    setState(() {
      _usernameCheck = valid ? _UsernameCheck.checking : null;
      if (_failure?.fieldErrors.containsKey('username') ?? false) {
        _failure = null;
      }
    });
    if (!valid) return;
    _usernameTimer = Timer(const Duration(milliseconds: 450), () async {
      final available = await widget.session.registrationUsernameAvailable(
        username,
      );
      if (!mounted || version != _usernameCheckVersion) return;
      setState(() {
        _usernameCheck = switch (available) {
          true => _UsernameCheck.available,
          false => _UsernameCheck.taken,
          null => _UsernameCheck.unavailable,
        };
      });
    });
  }

  String? _field(String name) => switch (_failure?.fieldErrors[name]) {
    'EMAIL_EXISTS' => 'Email đã được sử dụng.',
    'EMAIL_INVALID' => 'Email không hợp lệ.',
    'USERNAME_INVALID' =>
      'Dùng 3–30 ký tự gồm chữ cái A–Z, số hoặc dấu gạch dưới.',
    'USERNAME_EXISTS' => _usernameTakenMessage,
    'PASSWORD_INVALID' =>
      'Mật khẩu cần ít nhất $newPasswordMinLength ký tự và tối đa 72 byte.',
    'PASSWORD_CASE_REQUIRED' => passwordCaseRequired,
    'PASSWORD_BLOCKED' =>
      'Mật khẩu quá phổ biến hoặc từng bị lộ. Hãy chọn mật khẩu khác.',
    'OTP_INVALID' => 'Mã không hợp lệ hoặc đã hết hạn.',
    'PASSWORD_MISMATCH' => 'Mật khẩu nhập lại chưa khớp.',
    'REQUIRED' => 'Vui lòng nhập thông tin này.',
    _ => null,
  };

  @override
  Widget build(BuildContext context) {
    final title = widget.register ? 'Đăng ký' : 'Đăng nhập';
    return ListenableBuilder(
      listenable: widget.session,
      builder: (context, _) {
        final busy = widget.session.busy;
        final failure = _failure;
        final passwordValid =
            _password.text.isNotEmpty &&
            newPasswordFormatError(_password.text) == null;
        final confirmationMatches =
            _confirmation.text.isNotEmpty &&
            _confirmation.text == _password.text;
        return Scaffold(
          backgroundColor: AppTokens.canvas,
          appBar: AppBar(
            leading: BackButton(
              onPressed: busy ? null : () => context.go(_backPath),
            ),
            title: Text(title),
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
                  child: AutofillGroup(
                    onDisposeAction: AutofillContextAction.cancel,
                    child: Form(
                      key: _form,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Row(
                            children: [
                              const EditorialBrandMark(size: 32),
                              const SizedBox(width: AppTokens.space12),
                              Expanded(
                                child: Text(
                                  widget.register
                                      ? 'Tạo tài khoản ToMateTo'
                                      : 'Chào mừng trở lại',
                                  style: Theme.of(context).textTheme.titleLarge,
                                ),
                              ),
                            ],
                          ),
                          const SizedBox(height: AppTokens.space16),
                          if (widget.forPostAction &&
                              !widget.expired &&
                              !widget.register)
                            const Text('Đăng nhập để thích hoặc lưu bài viết.'),
                          if (widget.expired)
                            Container(
                              margin: const EdgeInsets.only(
                                bottom: AppTokens.space12,
                              ),
                              padding: const EdgeInsets.all(AppTokens.space12),
                              decoration: BoxDecoration(
                                color: AppTokens.errorBackground,
                                borderRadius: BorderRadius.circular(
                                  AppTokens.controlRadius,
                                ),
                              ),
                              child: const Text(
                                'Phiên đã hết. Vui lòng đăng nhập lại.',
                                style: TextStyle(color: AppTokens.error),
                              ),
                            ),

                          if (_awaitingRegistrationCode) ...[
                            const Text(
                              'Vui lòng kiểm tra email để nhận mã xác thực.',
                            ),
                            Text(_email.text.trim()),
                            const SizedBox(height: 12),
                            TextFormField(
                              autocorrect: false,
                              enableSuggestions: false,
                              controller: _otp,
                              enabled: !busy,
                              keyboardType: TextInputType.number,
                              maxLength: 6,
                              decoration: InputDecoration(
                                labelText: 'Mã xác minh đăng ký',
                                errorText: _field('otp'),
                              ),
                              validator: (value) =>
                                  RegExp(r'^[0-9]{6}$').hasMatch(value ?? '')
                                  ? null
                                  : 'Nhập đủ 6 chữ số.',
                              onFieldSubmitted: busy ? null : (_) => _submit(),
                            ),
                          ] else ...[
                            if (widget.register) ...[
                              TextFormField(
                                autocorrect: false,
                                enableSuggestions: false,
                                key: const ValueKey('register_username'),
                                controller: _username,
                                focusNode: _usernameFocus,
                                enabled: !busy,
                                autofillHints: const [
                                  AutofillHints.newUsername,
                                ],
                                decoration: InputDecoration(
                                  labelText: 'Tên đăng nhập',
                                  helperText: switch (_usernameCheck) {
                                    _UsernameCheck.checking =>
                                      'Đang kiểm tra tên đăng nhập…',
                                    _UsernameCheck.available =>
                                      'Tên đăng nhập này có thể sử dụng.',
                                    _UsernameCheck.unavailable =>
                                      serviceUnavailableMessage,
                                    _ => '3–30 ký tự gồm chữ cái A–Z, số hoặc dấu gạch dưới.',
                                  },
                                  helperMaxLines: 2,
                                  errorText:
                                      _usernameCheck == _UsernameCheck.taken
                                      ? _usernameTakenMessage
                                      : _field('username'),
                                  errorMaxLines: 2,
                                ),
                                onChanged: _checkUsername,
                                validator: (value) =>
                                    _validUsername(value ?? '')
                                    ? null
                                    : 'Tên đăng nhập chưa đúng định dạng.',
                              ),
                              const SizedBox(height: 12),
                              TextFormField(
                                autocorrect: false,
                                enableSuggestions: false,
                                controller: _name,
                                focusNode: _nameFocus,
                                enabled: !busy,
                                decoration: InputDecoration(
                                  labelText: 'Tên hiển thị',
                                  errorText: _field('displayName'),
                                ),
                                validator: (v) => (v ?? '').trim().isEmpty
                                    ? 'Vui lòng nhập tên hiển thị.'
                                    : null,
                              ),
                              const SizedBox(height: 12),
                            ],
                            TextFormField(
                              autocorrect: false,
                              enableSuggestions: false,
                              controller: _email,
                              focusNode: _emailFocus,
                              enabled: !busy,
                              keyboardType: TextInputType.emailAddress,
                              autofillHints: const [AutofillHints.email],
                              decoration: InputDecoration(
                                labelText: widget.register
                                    ? 'Email'
                                    : 'Email hoặc tên đăng nhập',
                                errorText: _field('email'),
                                helperText: widget.register
                                    ? 'Dùng email bạn có thể mở để nhận mã OTP.'
                                    : null,
                              ),
                              validator: (v) {
                                final value = (v ?? '').trim();
                                if (widget.register && !_validEmail(value)) {
                                  return 'Email không hợp lệ.';
                                }
                                return value.isEmpty
                                    ? 'Nhập email hoặc tên đăng nhập.'
                                    : null;
                              },
                            ),
                            const SizedBox(height: 12),
                            TextFormField(
                              controller: _password,
                              focusNode: _passwordFocus,
                              enabled: !busy,
                              obscureText: !_showPassword,
                              autocorrect: false,
                              enableSuggestions: false,
                              autovalidateMode: widget.register
                                  ? AutovalidateMode.onUserInteraction
                                  : AutovalidateMode.disabled,
                              onChanged: widget.register
                                  ? (_) =>
                                        _passwordEdited(confirmationOnly: false)
                                  : null,
                              autofillHints: [
                                widget.register
                                    ? AutofillHints.newPassword
                                    : AutofillHints.password,
                              ],
                              decoration: InputDecoration(
                                labelText: 'Mật khẩu',
                                helperText: widget.register
                                    ? (passwordValid
                                          ? 'Mật khẩu đúng định dạng.'
                                          : newPasswordHint)
                                    : null,
                                helperMaxLines: 2,
                                errorMaxLines: 2,
                                errorText: _field('password'),
                                suffixIcon: widget.register
                                    ? IconButton(
                                        tooltip: _showPassword
                                            ? 'Ẩn mật khẩu'
                                            : 'Hiện mật khẩu',
                                        onPressed: busy
                                            ? null
                                            : () => setState(
                                                () => _showPassword =
                                                    !_showPassword,
                                              ),
                                        icon: Icon(
                                          _showPassword
                                              ? Icons.visibility_off
                                              : Icons.visibility,
                                        ),
                                      )
                                    : null,
                              ),
                              validator: (v) {
                                final value = v ?? '';
                                if (value.isEmpty) {
                                  return 'Vui lòng nhập mật khẩu.';
                                }
                                return widget.register
                                    ? newPasswordFormatError(value)
                                    : null;
                              },
                              onFieldSubmitted: busy || widget.register
                                  ? null
                                  : (_) => _submit(),
                            ),
                            if (widget.register) ...[
                              const SizedBox(height: 12),
                              TextFormField(
                                key: const ValueKey(
                                  'register_password_confirmation',
                                ),
                                controller: _confirmation,
                                focusNode: _confirmationFocus,
                                enabled: !busy,
                                obscureText: !_showConfirmation,
                                autocorrect: false,
                                enableSuggestions: false,
                                autovalidateMode:
                                    AutovalidateMode.onUserInteraction,
                                onChanged: (_) =>
                                    _passwordEdited(confirmationOnly: true),
                                decoration: InputDecoration(
                                  labelText: 'Nhập lại mật khẩu',
                                  helperText: confirmationMatches
                                      ? 'Hai mật khẩu khớp nhau.'
                                      : null,
                                  errorText: _field('confirmPassword'),
                                  errorMaxLines: 2,
                                  suffixIcon: IconButton(
                                    tooltip: _showConfirmation
                                        ? 'Ẩn mật khẩu nhập lại'
                                        : 'Hiện mật khẩu nhập lại',
                                    onPressed: busy
                                        ? null
                                        : () => setState(
                                            () => _showConfirmation =
                                                !_showConfirmation,
                                          ),
                                    icon: Icon(
                                      _showConfirmation
                                          ? Icons.visibility_off
                                          : Icons.visibility,
                                    ),
                                  ),
                                ),
                                validator: (value) {
                                  if (value == null || value.isEmpty) {
                                    return 'Nhập lại mật khẩu.';
                                  }
                                  return value == _password.text
                                      ? null
                                      : 'Mật khẩu nhập lại chưa khớp.';
                                },
                                onFieldSubmitted: busy
                                    ? null
                                    : (_) => _submit(),
                              ),
                            ],
                          ],
                          if (failure != null && failure.fieldErrors.isEmpty)
                            Semantics(
                              liveRegion: true,
                              child: Text(switch (failure.kind) {
                                FailureKind.serviceUnavailable =>
                                  serviceUnavailableMessage,
                                FailureKind.unauthenticated => 'Thông tin đăng nhập hoặc mật khẩu chưa đúng.',
                                FailureKind.rateLimited =>
                                  failure.retryAfterSeconds == null
                                      ? 'Bạn đã thử quá nhiều lần. Vui lòng thử lại sau.'
                                      : 'Bạn đã thử quá nhiều lần. Thử lại sau ${failure.retryAfterSeconds} giây.',
                                FailureKind.outcomeUnknown => 'Chưa xác nhận được kết quả. Hãy thử đăng nhập nếu đã đăng ký.',
                                _ => 'Không thể hoàn tất. Vui lòng thử lại.',
                              }),
                            ),
                          const SizedBox(height: 16),
                          FilledButton(
                            onPressed: busy ? null : _submit,
                            child: Text(
                              busy
                                  ? 'Đang gửi…'
                                  : _awaitingRegistrationCode
                                  ? 'Xác minh đăng ký'
                                  : widget.register
                                  ? 'Gửi mã xác minh'
                                  : title,
                            ),
                          ),
                          if (_awaitingRegistrationCode)
                            TextButton(
                              onPressed: busy
                                  ? null
                                  : () {
                                      _otp.clear();
                                      setState(() {
                                        _failure = null;
                                        _awaitingRegistrationCode = false;
                                      });
                                    },
                              child: const Text('Quay lại đăng ký'),
                            ),
                          if (!widget.register)
                            TextButton(
                              onPressed: busy
                                  ? null
                                  : () => context.go(
                                      _authPath('/forgot-password'),
                                      extra: _email.text.trim(),
                                    ),
                              child: const Text('Quên mật khẩu?'),
                            ),
                          TextButton(
                            onPressed: busy
                                ? null
                                : () => context.go(
                                    _authPath(
                                      widget.register ? '/login' : '/register',
                                    ),
                                    extra: _email.text.trim(),
                                  ),
                            child: Text(
                              widget.register
                                  ? 'Chuyển sang đăng nhập'
                                  : 'Tạo tài khoản',
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
