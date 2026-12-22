# Security Statement

This document describes the security usage recommendations and vulnerability reporting channels for NPUSim.

## Running User Recommendations

For security reasons, it is not recommended that you run any command as an administrator account such as root. Follow the principle of least privilege.

## File Permission Control

- It is recommended that you set the umask value of the running system to 0027 or higher on hosts (including host machines) and in containers, ensuring that the default maximum permission is 750 for newly created directories and 640 for newly created files.
- Properly control the permissions of personal privacy data, commercial assets, source files, and sensitive content saved during operator development.
- During operator running, operator compilation files may be cached and stored in the `kernel_meta_*` directory under the running directory. You can control their permissions as needed.
- For detailed permission settings, see "A-Recommended Maximum Permissions for Files and Directories in Various Scenarios" below.

## Build Security Statement

When you build and install this project from source code, the build process generates intermediate files. It is recommended that you properly control the permissions of the intermediate files after the build is complete.

## Running Security Statement

- It is recommended that you write operator invocation scripts based on the resource status of the running environment, to prevent processes from exiting unexpectedly due to memory or disk space overruns.
- When an operator execution error occurs, the process exits and error messages are printed. It is recommended that you locate the cause based on the error messages (for example, enable synchronous execution or view logs).
- When operators are invoked through [PyTorch](https://gitee.com/ascend/pytorch), running errors may occur due to version mismatch. For details, refer to the [PyTorch Security Statement](https://gitee.com/ascend/pytorch#%E5%AE%89%E5%85%A8%E5%A3%B0%E6%98%8E).

## Vulnerability Reporting

If you discover a security vulnerability, report it through a private channel. Do not disclose it in public issues:

- Vulnerability management: [cann-community security](https://gitcode.com/cann/community/blob/master/security/security.md)

## Appendix

### A-Recommended Maximum Permissions for Files and Directories in Various Scenarios

| Type | Reference Maximum Linux Permission |
| --- | --- |
| User home directory | 750 (rwxr-x---) |
| Program files (including scripts and library files) | 550 (r-xr-x---) |
| Program file directory | 550 (r-xr-x---) |
| Configuration files | 640 (rw-r-----) |
| Configuration file directory | 750 (rwxr-x---) |
| Log files (recording complete or archived) | 440 (r--r-----) |
| Log files (being recorded) | 640 (rw-r-----) |
| Log file directory | 750 (rwxr-x---) |
| Debug files | 640 (rw-r-----) |
| Debug file directory | 750 (rwxr-x---) |
| Temporary file directory | 750 (rwxr-x---) |
| Maintenance and upgrade file directory | 770 (rwxrwx---) |
| Service data files | 640 (rw-r-----) |
| Service data file directory | 750 (rwxr-x---) |
| Key components, private keys, certificates, and ciphertext file directory | 700 (rwx------) |
| Key components, private keys, certificates, and encrypted ciphertext | 600 (rw-------) |
| Encryption and decryption APIs and scripts | 500 (r-x------) |

## Related Resources

- Detailed security statement: [Security Statement](./docs/en/security_statement.md)
