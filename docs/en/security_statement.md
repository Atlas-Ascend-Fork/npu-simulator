# Security Statement

## Running User Recommendations

For security reasons, it is not recommended that you run any command as an administrator account such as root. Follow the principle of least privilege.

## File Permission Control

- It is recommended that you set the umask value of the running system to 0027 or higher on hosts (including host machines) and in containers, ensuring that the default maximum permission is 750 for newly created directories and 640 for newly created files.
- It is recommended that you take security measures such as permission control for sensitive content, including personal privacy data, commercial assets, source files, and various files saved during operator development. For example, for permission control of the installation directory of this project and permission control of input public data files, set the permissions with reference to [A-Recommended Maximum Permissions for Files and Directories in Various Scenarios](#a-recommended-maximum-permissions-for-files-and-directories-in-various-scenarios).
- During operator running, operator compilation files may be cached in the `kernel_meta_*` directory under the running directory to speed up subsequent operator invocation. You can control the permissions of the generated files as needed.
- Proper permission control is required during installation and use. It is recommended that you set the permissions with reference to [A-Recommended Maximum Permissions for Files and Directories in Various Scenarios](#a-recommended-maximum-permissions-for-files-and-directories-in-various-scenarios).

## Build Security Statement

When you build and install this project from source code, you need to build it yourself. The build process generates intermediate files. It is recommended that you properly control the permissions of the intermediate files after the build is complete to ensure file security.

## Running Security Statement

- It is recommended that you write operator invocation scripts based on the resource status of the running environment. If an operator invocation script does not match the resource status, for example, the space used to generate input data or golden computation results exceeds the memory capacity limit, or the data saved locally by the script exceeds the disk space, errors may occur and the process may exit unexpectedly.
- When an operator execution error occurs, the process exits and error messages are printed. It is recommended that you locate the specific cause based on the error messages, including enabling synchronous operator execution and viewing log files.
- When operators are invoked through [PyTorch](https://gitee.com/ascend/pytorch), running errors may occur due to version mismatch. For details, refer to the [PyTorch Security Statement](https://gitee.com/ascend/pytorch#%E5%AE%89%E5%85%A8%E5%A3%B0%E6%98%8E).

## Vulnerability Mechanism

[Vulnerability management](https://gitcode.com/cann/community/blob/master/security/security.md)

## Appendix

### A-Recommended Maximum Permissions for Files and Directories in Various Scenarios

| Type | Reference Maximum Linux Permission |
| -------------- | ---------------  |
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
