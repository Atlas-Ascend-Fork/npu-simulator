# Usage Scenarios

## Kernel Direct Invocation Scenario

This section shows how to use the NPUSim tool to collect performance data of Ascend C operators through kernel direct invocation, taking operator invocation with the kernel call operator <<<>>> as an example.

### Preparation

1. Install the corresponding CANN tools and set up the environment variables as instructed in [Environment Installation](../quick_start/quick_install.md).

   ```bash
   # Apply the environment variables
   source ${install_path}/cann/set_env.sh
   ```

   ${install_path} indicates the specified installation path, installed in /usr/local/Ascend by default.

2. Click the [Vector add operator sample](https://gitcode.com/cann/cann-samples/blob/master/Samples/0_Introduction/vector_add/main.asc) to obtain the sample project, taking the Add vector addition operator as an example.

   ```bash
   # Note: download the cann-samples repository
   git clone https://gitcode.com/cann/cann-samples.git
   ```

### Procedure

1. Build the runnable operator executable file based on the instructions of the sample project. After the compilation, the executable file vector_add is generated in the project directory.

   ```bash
   # In the project root directory, run the following configuration command. The commands are for reference only; for details, see the repository README.
   cmake -S . -B build -DNPU_ARCH=dav-3510
   # Run the build command
   cmake --build build --target vector_add
   ```

2. Go to the directory of the executable file and run the simulation command.

   ```bash
   # In the vector_add build artifact directory, run the following simulation command.
   cd build/Samples/0_Introduction/vector_add/
   npusim record ./vector_add -s Ascend950 -g
   ```

3. If the following output appears, the operator performance data collection succeeds.

   ```bash
   Vector add completed successfully!
   Parallel Simulation: All threads are joined.
   ```

4. View the simulation report for performance analysis. For detailed operations, see the analysis of the [instruction pipeline diagram](./01_user_guide.md#instruction-pipeline-diagram) in the User Guide.

---

## PyTorch Invocation Scenario

The scenario of single-operator invocation through the PyTorch framework.

> **Disclaimer**: The PyTorch invocation scenario is supported on a best-effort basis and is implemented by injecting simulation environment variables into the subprocess. Its coverage mainly targets single-process, standard ACL operator dispatch pipelines. Affected by the matching between PyTorch/torch_npu versions and the simulation environment, device initialization, multi-process scenarios (such as DataLoader), graph compilation, and other complex pipelines, some scenarios may fail. In this case, it is recommended that you use the [kernel direct invocation scenario](#kernel-direct-invocation-scenario) to verify operator performance instead.

### Preparation

1. Install the corresponding CANN tools and set up the environment variables as instructed in [Environment Installation](../quick_start/quick_install.md).

   ```bash
   # Apply the environment variables
   source ${install_path}/cann/set_env.sh
   ```

   ${install_path} indicates the specified installation path, installed in /usr/local/Ascend by default.

2. Complete the installation of the PyTorch framework and the torch_npu plugin as instructed in [Ascend Extension for PyTorch Configuration and Installation](https://www.hiascend.com/document/detail/zh/Pytorch/60RC3/configandinstg/instg/insg_0001.html).

### Procedure

1. Prepare a basic PyTorch case test_add.py.

   ```python
   import torch
   import torch_npu
   from torch_npu.testing.testcase import TestCase, run_tests

   torch.npu.config.allow_internal_format = False


   class TestCustomAdd(TestCase):

       def test_add_custom(self):
           length = [8, 2048]
           x = torch.rand(length, device='cpu', dtype=torch.float16)
           y = torch.rand(length, device='cpu', dtype=torch.float16)

           torch.npu.synchronize()
           output = torch.add(x.npu(), y.npu()).cpu()
           torch.npu.synchronize()

           self.assertRtolEqual(output, x + y)


   if __name__ == "__main__":
       run_tests()
   ```

2. Use the simulation command to collect performance data.

   ```bash
   npusim record -s Ascend950 -g "python3 test_add.py"
   ```

3. If the following output appears, the operator performance data collection succeeds (the unittest output is subject to the actual execution result).

   ```bash
   Ran 1 test in 12.345s

   OK
   Parallel Simulation: All threads are joined.
   ```

4. View the simulation report for performance analysis. For detailed operations, see the analysis of the [instruction pipeline diagram](./01_user_guide.md#instruction-pipeline-diagram) in the User Guide.
